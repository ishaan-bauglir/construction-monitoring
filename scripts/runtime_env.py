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


def device() -> str:
    """Compute device: 'cpu' or 'cuda'.

    Resolution: explicit CM_DEVICE / runtime.json, else 'auto' which follows
    the hardware actually present. Platform is never consulted - Linux does not
    imply CUDA.
    """
    raw = str(load_config().get("device") or "auto").lower()
    if raw in ("cpu", "cuda"):
        return raw
    return "cuda" if gpu_present() else "cpu"


def threads() -> int:
    """CPU thread budget; 0 means "let the pipeline decide"."""
    try:
        return max(0, int(load_config().get("threads") or 0))
    except (TypeError, ValueError):
        return 0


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
        "pg_conn_file": cfg.get("pg_conn_file"),
        "runtime_config": str(CONFIG_PATH),
        "runtime_config_present": CONFIG_PATH.is_file(),
        "ollama_host": ollama_host(),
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
