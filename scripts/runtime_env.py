"""Platform runtime shim: the single place that knows Windows vs Linux.

The application source is byte-identical on every platform. Everything that
genuinely differs between the Windows-on-ARM64 laptop and the Red Hat GPU box
is resolved here instead of being sprinkled through the call sites:

  * the interpreter that owns the project's virtualenv
    (``.venv\\Scripts\\python.exe`` vs ``.venv/bin/python``)
  * the compute device the pipeline is launched on (``cpu`` vs ``cuda``)
  * the CPU thread budget handed to the pipeline
  * the on-disk location of the PostgreSQL connection file
    (``%LOCALAPPDATA%\\pgserver`` vs ``/etc/site-progress``)
  * whether Windows-specific probes (Smart App Control) mean anything at all
  * stdout/stderr encoding, so UTF-8 notes survive a C-locale systemd unit

Resolution order for every setting, highest priority first:

  1. an explicit environment variable (documented in ``OVERRIDES``)
  2. ``config/runtime.json`` next to the repo root (deployment overlay)
  3. a platform default derived from ``sys.platform``

stdlib only, and importing it must never fail: a broken config degrades to
platform defaults rather than taking the server down.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

# Mitigate CUDA memory fragmentation on crowded multi-process GPUs
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = Path(
    os.environ.get("CM_RUNTIME_CONFIG") or (ROOT / "config" / "runtime.json")
)

IS_WINDOWS = os.name == "nt"
IS_LINUX = sys.platform.startswith("linux")

#: Environment variable -> config key, for operators who prefer env to a file.
OVERRIDES = {
    "CM_DEVICE": "device",
    "CM_THREADS": "threads",
    "CM_WORKERS": "workers",
    "CM_WARM": "warm",
    "CM_VENV": "venv_dir",
    "CM_PG_CONN_FILE": "pg_conn_file",
    "CM_OLLAMA_HOST": "ollama_host",
}

_DEFAULTS = {
    # Platform plays NO part in the device choice. "Linux therefore CUDA" is
    # wrong: Ubuntu on a laptop is Linux, and a headless CPU-only server is
    # Linux. The device is a property of the MACHINE, not the OS, so the
    # default is "auto" - resolved from the hardware that is actually present.
    # An explicit CM_DEVICE / runtime.json value still wins, which is what
    # install.sh writes on the GPU box.
    "device": "auto",
    "threads": 0,  # 0 = ask torch / os.cpu_count at spawn time
    "workers": 0,  # 0 = derive from cores and memory
    "warm": True,  # keep a pipeline worker alive so models load once
    "venv_dir": ".venv",
    "pg_conn_file": "",
    "ollama_host": "http://127.0.0.1:11434",
}

_cache: dict | None = None


def default_pg_conn_file() -> str:
    """Where the PostgreSQL connection file lives.

    Never inside the project tree: the app server serves the whole project root
    over HTTP, so credentials must not be web-reachable.
    """
    if IS_WINDOWS:
        base = os.environ.get("LOCALAPPDATA") or str(Path.home())
        return str(Path(base) / "pgserver" / "conn.json")
    return "/etc/site-progress/conn.json"


def load_config(reload: bool = False) -> dict:
    """Merged settings: defaults <- config/runtime.json <- environment."""
    global _cache
    if _cache is not None and not reload:
        return _cache
    cfg = dict(_DEFAULTS)
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8-sig"))
        if isinstance(raw, dict):
            for k, v in raw.items():
                # null/absent means "use the platform default" - that is the
                # only correct setting for a file that ships to both platforms.
                # Keys starting with _ are documentation, not settings.
                if k.startswith("_") or v is None:
                    continue
                cfg[k] = v
    except (OSError, ValueError):
        pass  # no overlay is the normal case on the laptop
    for env_key, cfg_key in OVERRIDES.items():
        val = os.environ.get(env_key)
        if val:
            cfg[cfg_key] = val
    if not cfg.get("pg_conn_file"):
        cfg["pg_conn_file"] = default_pg_conn_file()
    if not str(cfg.get("device")):
        cfg["device"] = _DEFAULTS["device"]
    _cache = cfg
    return cfg


# --------------------------------------------------------------------- paths

def venv_python() -> str:
    """Absolute path to the project virtualenv interpreter, or '' if absent."""
    cfg = load_config()
    venv = Path(str(cfg.get("venv_dir") or ".venv"))
    if not venv.is_absolute():
        venv = ROOT / venv
    rel = "Scripts/python.exe" if IS_WINDOWS else "bin/python"
    return str(venv / rel)


def python_exe() -> str:
    """The interpreter to spawn child processes with.

    Prefers the project virtualenv (it is the one holding torch); falls back to
    whatever is running the server, which is the right answer under systemd
    after the venv has been activated.
    """
    py = venv_python()
    if py and Path(py).exists():
        return py
    return sys.executable


# -------------------------------------------------------------------- device

#: Cached hardware-presence answer. Cannot change without a reboot.
_GPU_PRESENT: bool | None = None

#: Windows exposes the driver as a DLL; present even when nvidia-smi is missing.
RT_NVIDIA_LIB = (Path(os.environ.get("SystemRoot", r"C:\Windows"))
                 / "System32" / "nvcuda.dll")


def gpu_present() -> bool:
    """Is there an NVIDIA GPU on this machine at all?

    Hardware presence, NOT torch usability - answering this must not import
    torch, because the server process deliberately never does (a broken engine
    should show as a red banner, not a dead server). Cheap signals:

      * nvidia-smi on PATH    (driver installed)
      * /dev/nvidia0 exists   (Linux, driver loaded)
      * nvcuda.dll exists     (Windows, driver installed)

    If a GPU is present but torch cannot use it, that is an install problem,
    not a device-selection problem, and preflight reports it as such.
    """
    global _GPU_PRESENT
    if _GPU_PRESENT is not None:
        return _GPU_PRESENT
    import shutil

    found = bool(shutil.which("nvidia-smi")) or RT_NVIDIA_LIB.exists()
    if not found:
        found = any(Path(f"/dev/nvidia{i}").exists() for i in range(8))
    _GPU_PRESENT = bool(found)
    return _GPU_PRESENT


def cuda_devices_ranked() -> list[str]:
    """Return list of available CUDA device strings ranked by free VRAM."""
    try:
        rc, out = _smi_query("--query-gpu=index,memory.free", "--format=csv,noheader,nounits")
        if rc == 0 and out.strip():
            candidates = []
            for line in out.splitlines():
                parts = [p.strip() for p in line.split(",") if p.strip()]
                if len(parts) >= 2:
                    idx = int(parts[0])
                    free_mb = float(parts[1])
                    candidates.append((free_mb, idx))
            if candidates:
                candidates.sort(reverse=True)
                return [f"cuda:{idx}" for _, idx in candidates]
    except Exception:
        pass
    return ["cuda:0"] if gpu_present() else []


def best_cuda_device() -> str:
    """Find the CUDA device index with the most free VRAM using nvidia-smi."""
    ranked = cuda_devices_ranked()
    return ranked[0] if ranked else ("cuda" if gpu_present() else "cpu")


def secondary_cuda_device() -> str:
    """Find a secondary CUDA device for offloading verifier/rendering tasks if available."""
    ranked = cuda_devices_ranked()
    if len(ranked) >= 2:
        return ranked[1]
    return ranked[0] if ranked else ("cuda" if gpu_present() else "cpu")


def multi_gpu_assignment() -> dict[str, str]:
    """Assign pipeline models across all available GPUs to maximize parallelism.
    
    4 GPUs: GDINO on GPU 0 & 1, SigLIP2 on GPU 2, SAM2 on GPU 3.
    3 GPUs: GDINO on GPU 0, SigLIP2 on GPU 1, SAM2 on GPU 2.
    2 GPUs: GDINO + SAM2 on GPU 0, SigLIP2 on GPU 1.
    1 GPU : All on GPU 0.
    """
    ranked = cuda_devices_ranked()
    if not ranked:
        return {"gdino": "cpu", "sam2": "cpu", "verifier": "cpu", "all_gpus": []}
    
    n = len(ranked)
    if n >= 4:
        return {
            "gdino": ranked[0],
            "gdino_workers": [ranked[0], ranked[1]],
            "verifier": ranked[2],
            "sam2": ranked[3],
            "all_gpus": ranked[:4]
        }
    elif n == 3:
        return {
            "gdino": ranked[0],
            "gdino_workers": [ranked[0]],
            "verifier": ranked[1],
            "sam2": ranked[2],
            "all_gpus": ranked[:3]
        }
    elif n == 2:
        return {
            "gdino": ranked[0],
            "gdino_workers": [ranked[0]],
            "verifier": ranked[1],
            "sam2": ranked[0],
            "all_gpus": ranked[:2]
        }
    else:
        return {
            "gdino": ranked[0],
            "gdino_workers": [ranked[0]],
            "verifier": ranked[0],
            "sam2": ranked[0],
            "all_gpus": ranked
        }


def device() -> str:
    """Compute device: 'cpu', 'cuda', or 'cuda:N'.

    Resolution: explicit CM_DEVICE / runtime.json, else 'auto' which follows
    the hardware actually present and selects the GPU with the most free memory.
    """
    raw = str(load_config().get("device") or "auto").lower()
    if raw.startswith("cuda:") or raw == "cpu":
        return raw
    if not gpu_present():
        return "cpu"
    best = best_cuda_device()
    return best or "cuda"


def threads() -> int:
    """CPU thread budget; 0 means "let the pipeline decide"."""
    try:
        return max(0, int(load_config().get("threads") or 0))
    except (TypeError, ValueError):
        return 0


def warm() -> bool:
    """Keep one pipeline worker alive so the models load once per server.

    Off means every job pays the full model load again - the pre-worker
    behaviour, kept as an escape hatch (CM_WARM=0) for debugging or for a host
    too small to hold the models between jobs.
    """
    val = load_config().get("warm", True)
    if isinstance(val, str):
        return val.strip().lower() not in ("0", "false", "no", "off", "")
    return bool(val)


def cpu_count() -> int:
    """Usable cores, or 0 if it cannot be determined."""
    try:
        return max(1, os.cpu_count() or 1)
    except Exception:  # noqa: BLE001
        return 1


def gpu_count() -> int:
    """Number of NVIDIA GPUs visible, counted without importing torch.

    Used only for reporting and for round-robin assignment; the worker pool is
    sized on CPU, not on this. The GPU is nowhere near saturated by this
    workload, so treating it as the constraint would waste the machine.
    """
    n = 0
    try:
        for i in range(64):
            if Path(f"/dev/nvidia{i}").exists():
                n += 1
    except Exception:  # noqa: BLE001
        pass
    if n == 0 and gpu_present():
        rc, out = _smi_query("--query-gpu=name", "--format=csv,noheader")
        n = len([x for x in out.splitlines() if x.strip()]) if rc == 0 else 1
    return n


def _smi_query(*args: str) -> tuple[int, str]:
    import shutil
    import subprocess

    smi = shutil.which("nvidia-smi")
    if not smi:
        return 127, ""
    try:
        p = subprocess.run([smi, *args], capture_output=True, text=True,
                           timeout=5)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except Exception:  # noqa: BLE001
        return 1, ""


def workers() -> int:
    """How many pipeline processes to run in parallel for one job.

    The analysis is CPU-bound (decode / resize / crop), with GPU inference a
    small fraction of per-image cost, so the pool is sized on CORES and not on
    GPUs. A Python thread cannot help - the GIL serialises exactly the work
    that dominates - so this means processes, one per shard of the image list.

    Budget: leave a couple of cores for the server, the HTTP threads and torch's
    own intra-op pool, then never exceed the memory that per-worker model
    loading can afford.
    """
    cfg = load_config()
    explicit = cfg.get("workers")
    if explicit not in (None, "", 0, "0"):
        try:
            return max(1, int(explicit))
        except (TypeError, ValueError):
            pass

    cores = cpu_count()
    n = max(1, cores - RESERVED_CORES)

    # Each worker loads its own copy of the models (~1.7 GB) plus a CUDA
    # context (~0.5 GB). Cap the pool so we do not OOM the host.
    per_worker_gb = WORKER_MEMORY_GB
    if mem_gb := total_memory_gb():
        n = min(n, max(1, int(mem_gb // per_worker_gb)))
    return max(1, n)


#: Cores left for the web server, its threads, and torch intra-op parallelism.
RESERVED_CORES = 2

#: Rough per-worker RAM: model weights + CUDA context + activations.
WORKER_MEMORY_GB = 3


def total_memory_gb() -> float:
    """Physical RAM in GiB, 0.0 if undeterminable."""
    try:
        if os.name == "nt":
            import ctypes

            class _M(ctypes.Structure):
                _fields_ = [("dwLength", ctypes.c_ulong),
                            ("dwMemoryLoad", ctypes.c_ulong),
                            ("ullTotalPhys", ctypes.c_ulonglong),
                            ("ullAvailPhys", ctypes.c_ulonglong),
                            ("ullTotalPageFile", ctypes.c_ulonglong),
                            ("ullAvailPageFile", ctypes.c_ulonglong),
                            ("ullTotalVirtual", ctypes.c_ulonglong),
                            ("ullAvailVirtual", ctypes.c_ulonglong),
                            ("ullAvailExtVirtual", ctypes.c_ulonglong)]

            m = _M()
            m.dwLength = ctypes.sizeof(_M)
            fn = ctypes.windll.kernel32.GlobalMemoryStatusEx
            fn.argtypes = [ctypes.POINTER(_M)]
            fn.restype = ctypes.c_int
            if fn(ctypes.byref(m)):
                return m.ullTotalPhys / (1024 ** 3)
            return 0.0
        for line in Path("/proc/meminfo").read_text().splitlines():
            if line.startswith("MemTotal:"):
                return int(line.split()[1]) / (1024 ** 2)
    except Exception:  # noqa: BLE001
        return 0.0
    return 0.0


def pipeline_device_args() -> list[str]:
    """The ``--device``/``--threads`` fragment for a pipeline spawn."""
    args = ["--device", device()]
    n = threads()
    if n > 0:
        args += ["--threads", str(n)]
    return args


# --------------------------------------------------------------- diagnostics

def supports_sac_probe() -> bool:
    """Smart App Control only exists on Windows; elsewhere report 'n/a'."""
    return IS_WINDOWS


def sac_state() -> str:
    """SAC status on Windows, 'n/a' everywhere else."""
    if not IS_WINDOWS:
        return "n/a"
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\CI\Policy",
        ) as k:
            v, _ = winreg.QueryValueEx(k, "VerifiedAndReputablePolicyState")
        return {0: "off", 1: "enforcement", 2: "evaluation"}.get(int(v), "unknown")
    except Exception:  # noqa: BLE001 - a missing key is a normal answer
        return "unknown"


def health_device() -> dict:
    """Device report for GET /api/health.

    Reports the *configured* device and whether it actually looks usable, so a
    misconfigured CUDA box is visible in the UI instead of silently running on
    CPU (or crashing the pipeline).
    """
    want = device()
    out = {"device": want, "device_available": False}
    try:
        import torch  # noqa: PLC0415 - probed in the server process on purpose
    except Exception:  # noqa: BLE001
        return out
    try:
        if want == "cuda":
            out["device_available"] = bool(torch.cuda.is_available())
            if out["device_available"]:
                out["gpu_name"] = torch.cuda.get_device_name(0)
        else:
            out["device_available"] = True
    except Exception:  # noqa: BLE001
        out["device_available"] = False
    return out


def ollama_host() -> str:
    return str(load_config().get("ollama_host") or _DEFAULTS["ollama_host"])


def describe() -> dict:
    """Everything the /api/health-style diagnostics and the installer need."""
    cfg = load_config()
    vpy = venv_python()
    return {
        "platform": sys.platform,
        "is_windows": IS_WINDOWS,
        "is_linux": IS_LINUX,
        "python": sys.executable,
        "venv_python": vpy,
        "venv_present": bool(vpy) and Path(vpy).exists(),
        "device": device(),
        "threads": threads(),
        "workers": workers(),
        "cpu_count": cpu_count(),
        "gpu_count": gpu_count(),
        "memory_gb": round(total_memory_gb(), 1),
        "pg_conn_file": cfg.get("pg_conn_file"),
        "runtime_config": str(CONFIG_PATH),
        "runtime_config_present": CONFIG_PATH.is_file(),
        "ollama_host": ollama_host(),
        "vlm_spec": get_vlm_spec(),
    }


def get_vlm_spec() -> dict:
    """Hardware-tiered VLM model selection.

    Selects the optimal vision model based on host hardware:
    - Tier 1 (Enterprise GPU: H200/A100 >= 40GB VRAM): Qwen 2.5-VL 32B or 72B
    - Tier 2 (Standard GPU: RTX 4090/A5000/T4 >= 14GB VRAM): Qwen 2.5-VL 7B
    - Tier 3 (Edge/Laptop/CPU: Snapdragon ARM64 / No CUDA): Lightweight local model
    """
    cfg = load_config()
    custom_model = cfg.get("vlm_model") or os.environ.get("CM_VLM_MODEL")
    if custom_model:
        return {
            "tier": "custom",
            "model_name": custom_model,
            "device": device(),
            "provider": "ollama",
            "supports_json": True,
            "hardware_desc": f"Custom override: {custom_model}"
        }

    vram_gb = 0.0
    gpu_name = ""
    if gpu_present():
        rc, out = _smi_query("--query-gpu=name,memory.total", "--format=csv,noheader,nounits")
        if rc == 0 and out.strip():
            try:
                line = out.splitlines()[0]
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 2:
                    gpu_name = parts[0]
                    vram_gb = float(parts[1]) / 1024.0
            except Exception:
                pass

    if vram_gb >= 38.0:
        return {
            "tier": "enterprise_gpu",
            "model_name": "qwen2.5-vl:32b",
            "fallback_model": "qwen2.5-vl:7b",
            "device": "cuda",
            "vram_gb": round(vram_gb, 1),
            "gpu_name": gpu_name or "NVIDIA Enterprise GPU (H200/A100)",
            "provider": "ollama",
            "supports_json": True,
            "timeout_s": 60,
            "hardware_desc": f"{gpu_name} ({round(vram_gb, 1)} GB VRAM)"
        }

    if vram_gb >= 12.0:
        return {
            "tier": "standard_gpu",
            "model_name": "qwen2.5-vl:7b",
            "fallback_model": "llama3.2-vision",
            "device": "cuda",
            "vram_gb": round(vram_gb, 1),
            "gpu_name": gpu_name or "NVIDIA Standard GPU",
            "provider": "ollama",
            "supports_json": True,
            "timeout_s": 40,
            "hardware_desc": f"{gpu_name} ({round(vram_gb, 1)} GB VRAM)"
        }

    # Laptop CPU / Snapdragon ARM64
    return {
        "tier": "edge_cpu",
        "model_name": "qwen2.5-vl:3b",
        "fallback_model": "moondream",
        "device": "cpu",
        "vram_gb": 0.0,
        "gpu_name": "None (CPU Inference)",
        "provider": "ollama",
        "supports_json": True,
        "timeout_s": 45,
        "hardware_desc": f"CPU ({cpu_count()} cores, {round(total_memory_gb(), 1)} GB RAM)"
    }


def configure_stdio() -> None:
    """Make stdout/stderr UTF-8 tolerant.

    Windows consoles still default to a legacy code page and a C-locale
    systemd unit defaults to ASCII; either one turns a non-ASCII note into a
    ``UnicodeEncodeError`` that kills a job mid-write.
    """
    for stream in (sys.stdout, sys.stderr):
        if stream is None:
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError, OSError):
            pass


configure_stdio()
