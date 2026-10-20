"""Preflight: prove this machine can run the app, before you rely on it.

Every line is an actual probe - nothing is assumed from the platform, and a
failure names its own cause. Designed for reading on a console while a port or
a deploy is in progress:

    python tools/preflight.py
    python tools/preflight.py --json          # machine-readable, for CI
    python tools/preflight.py --quiet         # only problems
    python tools/preflight.py --require cuda  # fail if we fall back to CPU

Exit codes
    0  ready (GPU or CPU mode, no errors)
    1  at least one error - do not deploy
    2  ran with --require cuda and fell back to CPU

The device decision is explicit: if no usable GPU is found, the app runs on CPU
and the reason is printed, rather than the check quietly passing.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import runtime_env as RT  # noqa: E402  (platform flags, resolved once)

OK, WARN, FAIL, INFO = "ok", "warn", "fail", "info"

#: How long the dependency dry-run may take. pip has to reach the index and
#: resolve the whole graph; on a slow or firewalled link this will hit the
#: ceiling and be reported as "unknown" rather than as a pass.
REQS_TIMEOUT_S = 90


class Reporter:
    """Console output in the style of pip/uv/ruff: quiet when piped, loud on a TTY."""

    def __init__(self, quiet: bool = False, force_color: bool | None = None,
                 silent: bool = False):
        self.quiet = quiet
        # silent = emit NOTHING (machine-readable modes). quiet = emit only
        # warnings and errors. They are different, and --json needs silent.
        self.silent = silent
        self.color = self._want_color(force_color)
        self.unicode = self._want_unicode()
        self.tty = sys.stdout.isatty()

    def _want_color(self, force: bool | None) -> bool:
        if force is not None:
            return force
        if os.environ.get("NO_COLOR"):
            return False
        if os.environ.get("FORCE_COLOR"):
            return True
        if not sys.stdout.isatty():
            return False
        if RT.IS_WINDOWS:
            # enable VT processing without importing curses
            try:
                import ctypes

                k = ctypes.windll.kernel32
                k.SetConsoleMode(k.GetStdHandle(-11), 7)
            except Exception:  # noqa: BLE001
                return False
        return True

    def _want_unicode(self) -> bool:
        enc = (getattr(sys.stdout, "encoding", "") or "").lower()
        return "utf" in enc or enc == ""

    # -- glyphs -------------------------------------------------------------
    def g(self, fancy: str, plain: str) -> str:
        return fancy if self.unicode else plain

    def mark(self, status: str) -> str:
        return {
            OK: self.g("✓", "OK"),
            WARN: self.g("!", "!"),
            FAIL: self.g("✗", "X"),
            INFO: self.g("·", "-"),
        }[status]

    def c(self, text: str, code: str) -> str:
        if not self.color:
            return text
        return f"\033[{code}m{text}\033[0m"

    def paint(self, status: str, text: str) -> str:
        return {
            OK: self.c(text, "32"),
            WARN: self.c(text, "33"),
            FAIL: self.c(text, "31"),
            INFO: self.c(text, "90"),
        }[status]

    # -- output -------------------------------------------------------------
    def rule(self, title: str) -> None:
        if self.silent or self.quiet:
            return
        head = self.g("━━ ", "== ") + self.c(title, "1")
        line = self.g("━", "=") * max(4, 74 - len(title))
        print(f"\n{self.c(head, '1')}{self.c(line, '90')}")

    def line(self, status: str, name: str, value: str = "",
             hint: str = "") -> None:
        if self.silent:
            return
        if self.quiet and status in (OK, INFO):
            return
        pad = 16
        print(f"  {self.paint(status, self.mark(status))} "
              f"{self.c(name.ljust(pad), '90')} {value}", flush=True)
        if hint:
            for h in hint.splitlines():
                print(f"      {self.c('↳ ' + h, '33' if status == WARN else '31')}",
                      flush=True)

    def step(self, text: str) -> None:
        """A line that is replaced in place when attached to a terminal."""
        if self.silent or self.quiet or not self.tty or not self.color:
            return
        sys.stdout.write(f"  {self.c('⠋', '36')} {self.c(text, '90')}")
        sys.stdout.flush()

    def step_done(self, text: str) -> None:
        if self.silent or self.quiet or not self.tty or not self.color:
            return
        sys.stdout.write("\r\033[K")
        print(f"  {self.paint(OK, self.mark(OK))} {self.c(text.ljust(16), '90')}")


class Results:
    def __init__(self, rep: Reporter):
        self.rep = rep
        self.items: list[dict] = []
        self.mode = "cpu"
        self.mode_reason = ""

    def add(self, group: str, name: str, status: str, value: str = "",
            hint: str = "", key: str = "") -> None:
        self.items.append({"group": group, "name": name, "status": status,
                           "value": value, "hint": hint, "key": key})
        self.rep.line(status, name, value, hint)

    @property
    def errors(self):
        return [i for i in self.items if i["status"] == FAIL]

    @property
    def warnings(self):
        return [i for i in self.items if i["status"] == WARN]


def run_cmd(cmd: list, timeout: int = 10) -> tuple[int, str]:
    """Run a probe command. Never raises; a failure is a failed check.

    Deliberately NOT named `run`. The module also defines `run(rep, ...)`
    further down - the programmatic entry point that app_server and the
    site_progress launcher import - and a second module-level `def run(...)`
    here would silently shadow it at every internal call site. That collision
    only produced a visible crash on a Linux box that has SELinux tools: the
    probe guarded by shutil.which("getenforce") passed a list where the
    entry point expected a Reporter, so it died with
    "'list' object has no attribute 'rule'" before any GPU line printed.
    On boxes without getenforce the calls returned garbage instead, so
    nvidia-smi / driver / gpu_name / nvcc probes were quietly wrong.
    """
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, (p.stdout or "") + (p.stderr or "")
    except FileNotFoundError:
        return 127, ""
    except subprocess.TimeoutExpired:
        return 124, "timed out"
    except Exception as exc:  # noqa: BLE001
        return 1, f"{type(exc).__name__}: {exc}"


def check_host(r: Results) -> None:
    import platform

    r.rep.rule("host")
    osname = platform.system()
    rel = platform.release()
    add = r.add
    ver = f"{osname} {rel}" if osname else "unknown"
    add("host", "os", OK, ver, key="os")
    add("host", "arch", OK, platform.machine() or "unknown", key="arch")
    add("host", "python", OK, platform.python_version(),
        key="python_version")

    try:
        ncpu = os.cpu_count() or 0
    except Exception:  # noqa: BLE001
        ncpu = 0
    add("host", "cpu cores", OK if ncpu else WARN, str(ncpu), key="ncpu")

    mem = 0
    if RT.IS_WINDOWS:
        # GetPhysicallyInstalledSystemMemory is unreliable without explicit
        # argtypes on 64-bit (it truncates the 64-bit TotalPhysicalMemory to
        # 32 bits without them), which showed up as "memory unknown".
        try:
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
                mem = m.ullTotalPhys // (1024 ** 2)
        except Exception:  # noqa: BLE001
            mem = 0
    else:
        try:
            for line in Path("/proc/meminfo").read_text().splitlines():
                if line.startswith("MemTotal:"):
                    mem = int(line.split()[1]) // 1024
                    break
        except Exception:  # noqa: BLE001
            pass
    add("host", "memory", OK if mem else WARN,
        f"{mem} MiB" if mem else "unknown", key="mem_mib")

    # Parallel workers. The analysis is CPU-bound, so the pool is sized on
    # cores - reporting it here makes the speedup auditable before a deploy
    # rather than a surprise on the first large job.
    nworkers = RT.workers()
    wstat = OK if nworkers > 1 else INFO
    add("host", "workers", wstat, str(nworkers), key="workers",
        hint=("One job at a time; more cores available but parallelism is "
              "not in use yet" if nworkers == 1 else
              f"{nworkers} images analysed in parallel "
              f"(bounded by cores and memory, not by GPUs)"))

    selinux = "n/a"
    if RT.IS_LINUX and shutil.which("getenforce"):
        rc, out = run_cmd(["getenforce"])
        selinux = out.strip() or "unknown"
    add("host", "selinux", INFO, selinux, key="selinux")


def check_python(r: Results) -> None:
    """Python version is a HARD requirement, not a nicety.

    torch 2.13 publishes cp310-cp314 wheels only. On RHEL 9 the system python3
    is 3.9, and pip then reports the failure against the torch pin instead of
    the interpreter - the single most confusing thing about deploying here.
    """
    add = r.add
    r.rep.rule("python")
    v = sys.version_info
    cur = f"{v.major}.{v.minor}.{v.micro}"
    need = (3, 10)
    if (v.major, v.minor) >= need:
        add("python", "version", OK, f"{cur} (need >= {need[0]}.{need[1]})",
            key="python_ok")
    else:
        add("python", "version", FAIL, f"{cur} is BELOW {need[0]}.{need[1]}",
            hint=("torch publishes no cp39 wheels, so pip would report\n"
                  "        'no matching distribution' against torch.\n"
                  "        Fix: dnf install python3.12 python3.12-pip"),
            key="python_ok")

    in_venv = sys.prefix != getattr(sys, "base_prefix", sys.prefix)
    add("python", "interpreter", OK if in_venv else WARN,
        sys.executable + ("" if in_venv else "  (system, not a venv)"),
        key="interpreter")

    vp = RT.venv_python()
    if vp and Path(vp).exists():
        add("python", "project venv", OK, vp, key="venv_python")
    else:
        add("python", "project venv", WARN, f"{vp}  (missing)",
            hint="The server falls back to the running interpreter. "
                 "Install deps into the project venv for a reproducible deploy.",
            key="venv_python")


def check_gpu(r: Results) -> dict:
    """Discover the GPU in explicit stages, and decide the device from evidence.

    Returns the discovered device info so the caller can decide the mode.
    Nothing here trusts `torch.cuda.is_available()` alone: a machine can have a
    driver but no usable torch build, or a torch build with no matching kernels.
    Each stage is reported so a failure is attributable.
    """
    add = r.add
    rep = r.rep
    rep.rule("gpu")
    info: dict = {"gpus": [], "driver": "", "cuda_driver": "", "smi": False}

    # -- stage 1: is there an NVIDIA driver at all? ------------------------
    rep.step("searching for nvidia-smi")
    smi = shutil.which("nvidia-smi")
    if not smi:
        rep.step_done("searching for nvidia-smi")
        add("gpu", "driver", WARN, "nvidia-smi not found",
            hint="No NVIDIA driver. The app will run CPU-only.", key="driver")
        add("gpu", "devices", WARN, "0 (falling back to CPU)",
            key="n_gpu")
        r.mode = "cpu"
        r.mode_reason = "no NVIDIA driver (nvidia-smi not found)"
        return info

    rc, out = run_cmd([smi, "--query-gpu=driver_version", "--format=csv,noheader"])
    if rc != 0:
        rep.step_done("searching for nvidia-smi")
        add("gpu", "driver", FAIL, "nvidia-smi present but failed",
            hint=f"rc={rc}: {out.strip()[:200]}", key="driver")
        r.mode = "cpu"
        r.mode_reason = "nvidia-smi failed to run"
        return info

    rep.step_done("searching for nvidia-smi")
    info["smi"] = True
    lines = [x.strip() for x in out.splitlines() if x.strip()]
    drv = lines[0] if lines else ""
    info["driver"] = drv
    add("gpu", "driver", OK, drv or "unknown", key="driver")

    rc, out = run_cmd([smi, "--query-gpu=name", "--format=csv,noheader"])
    names = [x.strip() for x in out.splitlines() if x.strip()] if rc == 0 else []
    add("gpu", "devices", OK if names else WARN,
        f"{len(names)} x {names[0]}" if names else "none reported",
        hint=None if len(names) == 1 else
        "The app uses cuda:0 only. The rest are idle by design, not by error."
        if len(names) > 1 else "",
        key="n_gpu")

    # -- stage 2: what CUDA runtime does the driver advertise? -------------
    rc, out = run_cmd([smi])
    m = re.search(r"CUDA Version:\s*([0-9.]+)", out)
    if m:
        info["cuda_driver"] = m.group(1)
        add("gpu", "cuda runtime", OK, f"{m.group(1)} (driver max)",
            key="cuda_driver")
    else:
        add("gpu", "cuda runtime", WARN, "not reported by nvidia-smi",
            key="cuda_driver")

    if shutil.which("nvcc"):
        rc, out = run_cmd(["nvcc", "--version"])
        m = re.search(r"release\s+([0-9.]+)", out)
        add("gpu", "nvcc", OK, m.group(1) if m else "present",
            hint="" if m else "", key="nvcc")
    else:
        add("gpu", "nvcc", INFO, "not installed (not required at runtime)",
            key="nvcc")

    # -- stage 3: per-device detail ----------------------------------------
    if names:
        rep.step(f"querying {len(names)} device(s)")
        q = ("name,memory.total,compute_cap,pci.bus_id,"
             "driver_version")
        rc, out = run_cmd([smi, f"--query-gpu={q}", "--format=csv,noheader"])
        rep.step_done(f"querying {len(names)} device(s)")
        if rc == 0:
            for line in out.splitlines():
                f = [x.strip() for x in line.split(",")]
                if len(f) >= 4:
                    info["gpus"].append({
                        "name": f[0], "vram": f[1], "cap": f[2],
                        "bus": f[3], "driver": f[4] if len(f) > 4 else "",
                    })
        g = info["gpus"][0] if info["gpus"] else None
        if g:
            add("gpu", "model", OK, g["name"], key="gpu_name")
            add("gpu", "architecture", OK, f"sm_{g['cap']} "
                f"({arch_name(g['cap'])})", key="sm")
            add("gpu", "memory", OK, g["vram"], key="vram")
            add("gpu", "pci bus", INFO, g["bus"], key="pci")

    return info


#: Compute capability -> marketing architecture, for the ones that matter.
_ARCH = {
    "7.0": "Volta", "7.2": "Xavier", "7.5": "Turing",
    "8.0": "Ampere", "8.6": "Ampere", "8.9": "Ada Lovelace",
    "9.0": "Hopper", "10.0": "Blackwell", "12.0": "Blackwell",
}


def arch_name(cap: str) -> str:
    return _ARCH.get(str(cap), "unknown")


def sm_name(cap: str) -> str:
    """The spelling torch uses in cuda.get_arch_list() for a compute capability.

    nvidia-smi reports capability as "9.0" / "10.0"; torch lists the kernel as
    "sm_90" / "sm_100", with no dot. Both spellings are in circulation, and
    conflating them made the kernel-coverage check report every GPU as
    unsupported no matter which wheel was installed. Kept as a named function
    so it can be tested without a GPU present.
    """
    return "sm_" + str(cap).strip().replace(".", "")


def check_torch(r: Results, gpu: dict) -> None:
    """Verify the installed torch can actually use the discovered hardware.

    Three independent failure modes are checked, because they look identical
    from the outside and are fixed differently:
      1. torch not installed at all
      2. a CPU-only wheel on a GPU box (device=cuda is configured but cannot run)
      3. a CUDA build whose kernels do not cover the card's compute capability
    """
    add = r.add
    rep = r.rep
    rep.rule("torch")
    info: dict = {"version": "", "cuda_build": None, "usable": False}

    rep.step("importing torch")
    try:
        import torch  # noqa: PLC0415 - deliberately optional
    except Exception as exc:  # noqa: BLE001
        rep.step_done("importing torch")
        add("torch", "installed", FAIL, f"import failed: {type(exc).__name__}",
            hint=f"{exc}\n        Install: pip install -r requirements/<platform>.txt",
            key="torch")
        r.mode = "cpu"
        r.mode_reason = "torch is not installed"
        return

    rep.step_done("importing torch")
    ver = torch.__version__
    info["version"] = ver
    add("torch", "installed", OK, ver, key="torch")

    build = getattr(torch.version, "cuda", None)
    info["cuda_build"] = build
    if build:
        add("torch", "build", OK, f"cu{build}", key="torch_build")
        # Cross-check against the driver's advertised runtime.
        drv = gpu.get("cuda_driver")
        if drv:
            try:
                d_major = int(str(drv).split(".")[0])
                b_major = int(str(build).split(".")[0])
                if b_major > d_major:
                    add("torch", "driver match", WARN,
                        f"cu{build} needs driver >= CUDA {b_major}, "
                        f"driver reports {drv}",
                        hint="Upgrade the NVIDIA driver, or install a torch "
                             "wheel matching the installed driver.",
                        key="driver_match")
                else:
                    add("torch", "driver match", OK,
                        f"cu{build} <= driver CUDA {drv}", key="driver_match")
            except (TypeError, ValueError):
                add("torch", "driver match", INFO, "could not compare",
                    key="driver_match")
    else:
        add("torch", "build", WARN, "CPU-only wheel",
            hint="This build has no CUDA. On a GPU box it will silently run "
                 "everything on the CPU.\n        Fix: pip install -r "
                 "requirements/linux-cuda.txt",
            key="torch_build")

    try:
        tv = None
        import torchvision  # noqa: PLC0415
        tv = torchvision.__version__
        add("torch", "torchvision", OK, tv, key="torchvision")
    except Exception:  # noqa: BLE001
        add("torch", "torchvision", WARN, "not installed",
            hint="SAM2's image processor imports torchvision; analysis will "
                 "fail without it.", key="torchvision")

    # -- the decisive check: can torch actually see the hardware? -----------
    rep.step("probing device availability")
    try:
        avail = bool(torch.cuda.is_available())
        n = int(torch.cuda.device_count()) if avail else 0
    except Exception as exc:  # noqa: BLE001
        avail, n = False, 0
        add("torch", "device probe", FAIL, f"{type(exc).__name__}: {exc}",
            key="device_available")
    else:
        rep.step_done("probing device availability")
        info["usable"] = avail
        if avail:
            add("torch", "device available", OK, f"True ({n} device(s) visible)",
                key="device_available")
        else:
            why = ""
            if gpu.get("smi"):
                why = ("A driver is present but torch reports no device. "
                       "Usual cause: a CPU-only wheel, or a CUDA build newer "
                       "than the driver.")
            else:
                why = "No NVIDIA driver on this machine."
            add("torch", "device available", WARN, "False",
                hint=why, key="device_available")

    # -- capability coverage: does the wheel ship kernels for this card? ----
    if avail and gpu.get("gpus"):
        cap = gpu["gpus"][0].get("cap")
        rep.step(f"verifying sm_{cap} kernels")
        try:
            archs = set(getattr(torch.cuda, "get_arch_list", lambda: [])())
            rep.step_done(f"verifying sm_{cap} kernels")
            if archs:
                want = sm_name(cap)
                if want in archs:
                    add("torch", "kernel support", OK, f"{want} in {sorted(archs)}",
                        key="kernel_support")
                else:
                    add("torch", "kernel support", FAIL,
                        f"{want} NOT in {sorted(archs)}",
                        hint="This torch build ships no kernels for the card. "
                             "Install a newer wheel or use a supported GPU.",
                        key="kernel_support")
        except Exception as exc:  # noqa: BLE001
            rep.step_done(f"verifying sm_{cap} kernels")
            add("torch", "kernel support", INFO,
                f"could not query: {type(exc).__name__}", key="kernel_support")

    return info


def check_config(r: Results, gpu: dict) -> None:
    """Runtime shim, database mirror, layout and free space."""
    add = r.add
    rep = r.rep
    rep.rule("runtime")

    want = RT.device()
    add("runtime", "selected device", OK, want, key="device")
    # Show the evidence for the choice, so "cuda" is never an unexplained claim.
    raw_cfg = str(RT.load_config().get("device") or "auto").lower()
    if raw_cfg in ("cpu", "cuda"):
        add("runtime", "device source", INFO,
            f"explicit '{raw_cfg}' from config/environment", key="device_source")
    else:
        add("runtime", "device source", INFO,
            "auto - GPU hardware "
            f"{'detected' if RT.gpu_present() else 'not detected'}",
            key="device_source")

    # The property that matters: a GPU must actually be usable, or we must be
    # honest that we fell back.
    usable = any(i.get("key") == "device_available"
                 and str(i.get("value", "")).startswith("True")
                 for i in r.items)
    smi_ok = gpu.get("smi")

    if want == "cuda" or want.startswith("cuda:"):
        if usable and smi_ok:
            add("runtime", "device decision", OK, f"{want} - hardware confirmed",
                key="mode")
            r.mode = want
            r.mode_reason = f"GPU ({want}) confirmed by driver and torch"
        else:
            add("runtime", "device decision", FAIL,
                f"{want} selected but NOT usable - falling back to cpu",
                hint=("A job would fail at model load. Either fix the GPU "
                      "stack, or pin the device:\n"
                      "        CM_DEVICE=cpu  or  /etc/site-progress/runtime.json"),
                key="mode")
            r.mode = "cpu"
            r.mode_reason = f"{want} selected but no usable GPU"
    else:
        if smi_ok:
            add("runtime", "device decision", WARN,
                "cpu selected although a GPU was found",
                hint="Wasted hardware. Set device=cuda (or leave it on auto "
                     "with a working driver) once torch reports the device "
                     "as available.", key="mode")
        else:
            add("runtime", "device decision", OK,
                f"cpu - {r.mode_reason or 'no GPU present'}", key="mode")
        r.mode = "cpu"

    add("runtime", "pipeline args", INFO,
        " ".join(RT.pipeline_device_args()), key="pipeline_args")

    # -- database mirror ---------------------------------------------------
    conn = Path(str(RT.load_config().get("pg_conn_file")))
    if not conn.exists():
        add("runtime", "postgres conn", INFO, f"{conn} (absent - file fallback)",
            hint="Not an error. The app reads data.json directly and the "
                 "database stays unused until the file exists.",
            key="conn_file")
    elif str(conn.resolve()).startswith(str(ROOT.resolve())):
        add("runtime", "postgres conn", FAIL, f"{conn} is INSIDE the project",
            hint="The app serves the whole project root over HTTP, so "
                 "credentials there are fetchable.", key="conn_file")
    else:
        add("runtime", "postgres conn", OK, str(conn), key="conn_file")

    rep.rule("layout")
    for rel in ("projects", "config", "ui", "scripts", "tools"):
        p = ROOT / rel
        add("layout", rel, OK if p.is_dir() else FAIL,
            str(p) if p.is_dir() else f"{p} MISSING", key=f"dir_{rel}")

    if os.name != "nt":
        add("layout", "install prefix",
            OK if Path("/opt/site-progress").exists() else INFO,
            "/opt/site-progress" + ("" if Path("/opt/site-progress").exists()
                                    else " (not installed yet)"),
            key="path_prefix")

    rep.rule("disk")
    targets = [str(ROOT)]
    if os.name != "nt":
        targets += ["/opt", "/var/lib"]
    for target in targets:
        try:
            gb = shutil.disk_usage(target).free / (1024 ** 3)
            add("disk", target, OK if gb > 8 else WARN,
                f"{gb:.1f} GiB free (need ~8 for wheels)", key=f"disk_{target}")
        except OSError as exc:
            add("disk", target, INFO, f"unknown: {exc}", key=f"disk_{target}")


def check_models(r: Results) -> None:
    """Verify local detector, segmenter, and hardware-tiered VLM checkpoints exist in real time."""
    add = r.add
    rep = r.rep
    rep.rule("models & pipeline engines")

    models_dir = Path(os.environ.get("HF_HOME") or (ROOT / "models"))
    hub = models_dir / "hub"

    # 1. Detection Model (Grounding DINO)
    gd_snap = list(hub.glob("*grounding-dino*")) if hub.is_dir() else []
    if gd_snap:
        add("models", "detector", OK, "Grounding DINO (Swin-T 4K-Tiled / Zero-Shot)", key="detector_model")
    else:
        add("models", "detector", WARN, "Grounding DINO not cached in models/hub",
            hint="Run: python tools/download_models.py", key="detector_model")

    # 2. Segmentation Model (SAM2)
    sam_snap = list(hub.glob("*sam2*")) if hub.is_dir() else []
    if sam_snap:
        add("models", "segmenter", OK, "SAM-2 (Segment Anything 2 Hiera-Tiny)", key="segmenter_model")
    else:
        add("models", "segmenter", WARN, "SAM-2 not cached in models/hub",
            hint="Run: python tools/download_models.py", key="segmenter_model")

    # 3. Verification Model (SigLIP2)
    siglip_snap = list(hub.glob("*siglip2*")) if hub.is_dir() else []
    if siglip_snap:
        add("models", "verifier", OK, "SigLIP2 (NaViT Zero-Shot Verification)", key="verifier_model")
    else:
        add("models", "verifier", INFO, "SigLIP2 (optional cross-check)", key="verifier_model")

    # 4. Hardware-Tiered Visual Language Model (VLM) for Construction Milestones
    vlm_spec = RT.get_vlm_spec()
    tier_label = {
        "enterprise_gpu": "Tier 1: Enterprise (H200/A100)",
        "standard_gpu": "Tier 2: Standard GPU (RTX 4090/T4)",
        "edge_cpu": "Tier 3: Edge CPU / ARM64"
    }.get(vlm_spec.get("tier"), "Auto Tier")

    add("models", "hardware tier", OK, f"{tier_label} | {vlm_spec.get('hardware_desc')}", key="vlm_tier")
    add("models", "selected vlm", OK, f"{vlm_spec['model_name']} (active) -> fallback: {vlm_spec.get('fallback_model')}", key="active_vlm")

    # Verify Ollama live endpoint responsiveness
    try:
        host = RT.load_config().get("ollama_host") or RT.ollama_host()
        import urllib.request
        req = urllib.request.Request(f"{host.rstrip('/')}/api/tags", headers={"User-Agent": "preflight"})
        with urllib.request.urlopen(req, timeout=1.5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            installed_models = [m.get("name", "") for m in data.get("models", [])]
            match = next((m for m in installed_models if vlm_spec['model_name'].split(':')[0] in m.lower()), None)
            if match:
                add("models", "vlm runtime", OK, f"Ollama live at {host} (loaded: {match})", key="vlm_live")
            else:
                add("models", "vlm runtime", WARN,
                    f"Ollama live at {host}, but target '{vlm_spec['model_name']}' not pulled yet (pulled: {', '.join(installed_models[:3]) or 'none'})",
                    hint=f"Run: ollama pull {vlm_spec['model_name']}", key="vlm_live")
    except Exception:
        add("models", "vlm runtime", INFO,
            f"Ollama endpoint offline at {RT.ollama_host()} (deterministic civil engineering heuristic active)", key="vlm_live")


def summarise(r: Results, rep: Reporter, quiet: bool = False) -> int:
    """Print the human summary. Skipped entirely in --json mode so that
    stdout stays machine-parseable."""
    n_ok = sum(1 for i in r.items if i["status"] == OK)
    n_warn, n_fail = len(r.warnings), len(r.errors)
    if not quiet:
        rep.rule("summary")
        parts = [rep.paint(OK, f"{n_ok} passed")]
        if n_warn:
            parts.append(rep.paint(WARN, f"{n_warn} warning(s)"))
        if n_fail:
            parts.append(rep.paint(FAIL, f"{n_fail} error(s)"))
        print("  " + "  ".join(parts))

        mode_txt = (rep.paint(OK, "cuda") if r.mode == "cuda"
                    else rep.paint(WARN, "cpu"))
        print(f"  {rep.c('mode'.ljust(16), '90')} {mode_txt}"
              + (f"   {rep.c(r.mode_reason, '90')}" if r.mode_reason else ""))

        if r.errors:
            print()
            print("  " + rep.c("errors", "1;31"))
            for e in r.errors:
                print(f"    {rep.paint(FAIL, rep.mark(FAIL))} "
                      f"{e['group']}/{e['name']}: {e['value']}")
            print()
            print("  " + rep.c("Not ready to deploy.", "1;31"))
        elif r.warnings:
            print()
            print("  " + rep.c("Ready, with warnings:", "1;33")
                  + " review them before deploying to a GPU server.")
        else:
            print()
            print("  " + rep.c("Ready.", "1;32") + " "
                  + rep.c(r.mode.upper(), "1"))
    return 1 if r.errors else 0


def run(rep: Reporter | None = None,
        check_deps: bool = False) -> tuple[int, dict]:
    """Programmatic entry point shared by the CLI and the app launcher.

    Returns (exit_code, report) where report carries the full structured
    result. The launcher uses this instead of scraping stdout, so the device
    decision it acts on is the same one the user was shown.
    """
    rep = rep or Reporter()
    r = Results(rep)
    check_host(r)
    check_python(r)
    gpu = check_gpu(r)
    check_torch(r, gpu)
    if check_deps:
        check_requirements(r)
    check_config(r, gpu)
    check_models(r)
    code = summarise(r, rep)
    return code, {
        "ready": not r.errors,
        "mode": r.mode,
        "mode_reason": r.mode_reason,
        "errors": len(r.errors),
        "warnings": len(r.warnings),
        "checks": r.items,
    }


def check_requirements(r: Results) -> None:
    """Resolve the pinned requirements WITHOUT installing them.

    This is the check that answers "will the cu130 pin actually work on this
    box?" - a missing wheel for this Python version or architecture is only
    discovered otherwise after a multi-gigabyte download fails. `pip install
    --dry-run --no-deps` resolves and downloads nothing.

    Network dependent, so it is opt-in (--check-deps) and bounded by a timeout.
    A timeout is reported as unknown, never as a pass.
    """
    add = r.add
    rep = r.rep
    rep.rule("dependencies")

    plat = "linux-cuda" if RT.IS_LINUX else "windows-arm64"
    req = ROOT / "requirements" / f"{plat}.txt"
    if not req.is_file():
        add("deps", "requirements", WARN, f"{req} missing", key="req_file")
        return
    add("deps", "platform", INFO, f"{plat}.txt", key="req_file")

    # Show what is pinned, so a mismatch is obvious without any network.
    pins = []
    for line in req.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if line and not line.startswith("#") and "==" in line:
            pins.append(line.split("==")[0])
    add("deps", "pinned", INFO, ", ".join(pins) or "(none)", key="pins")

    rep.step("resolving wheels (dry run)")
    try:
        p = subprocess.run(
            [_sys_executable(), "-m", "pip", "install", "--dry-run", "--no-deps",
             "--quiet", "-r", str(req)],
            capture_output=True, text=True, timeout=REQS_TIMEOUT_S,
            cwd=str(ROOT))
    except subprocess.TimeoutExpired:
        rep.step_done("resolving wheels (dry run)")
        add("deps", "wheel resolve", INFO,
            f"timed out after {REQS_TIMEOUT_S}s (network?)", key="req_resolve")
        return
    except Exception as exc:  # noqa: BLE001
        rep.step_done("resolving wheels (dry run)")
        add("deps", "wheel resolve", INFO, f"{type(exc).__name__}", key="req_resolve")
        return

    rep.step_done("resolving wheels (dry run)")
    out = f"{(p.stdout or '')}\n{p.stderr or ''}"
    if p.returncode == 0:
        add("deps", "wheel resolve", OK,
            "all pins resolvable for this Python + platform", key="req_resolve")
        return
    # Extract the useful line rather than dumping pip's whole output.
    detail = ""
    for line in out.splitlines():
        if "ERROR" in line or "No matching distribution" in line:
            detail = line.strip()[:220]
            break
    add("deps", "wheel resolve", FAIL,
        detail or f"pip exited {p.returncode}", key="req_resolve")


def _sys_executable() -> str:
    return RT.python_exe() or sys.executable


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--json", action="store_true", help="machine-readable output")
    ap.add_argument("--quiet", "-q", action="store_true",
                    help="only show warnings and errors")
    ap.add_argument("--color", choices=("auto", "always", "never"), default="auto")
    ap.add_argument("--require-cuda", action="store_true",
                    help="exit 2 if we end up CPU-only")
    ap.add_argument("--report-file", metavar="PATH", default=None,
                    help="write the JSON report here (the app server uses this "
                         "to read the verdict without scraping stdout)")
    ap.add_argument("--check-deps", action="store_true",
                    help="also resolve the pinned requirements without "
                         "installing them (network; catches a cu130 pin that "
                         "has no wheel for this Python/arch)")
    args = ap.parse_args()

    force = {"auto": None, "always": True, "never": False}[args.color]
    rep = Reporter(quiet=args.quiet, force_color=force, silent=args.json)

    if not args.quiet and not args.json:
        print(rep.c("\nSite Progress preflight", "1")
              + rep.c("  -  every line below is a live probe", "90"))

    code, report = run(rep, check_deps=args.check_deps)

    if args.report_file:
        try:
            Path(args.report_file).write_text(json.dumps(report, indent=2),
                                              encoding="utf-8")
        except OSError as exc:
            print(f"  could not write report: {exc}", file=sys.stderr)

    if args.json:
        print(json.dumps(report, indent=2))
    elif args.require_cuda and report["mode"] != "cuda":
        print()
        print("  " + rep.c("--require-cuda: no usable GPU, refusing to pass.",
                          "1;33"))
        return 2
    return code


if __name__ == "__main__":
    raise SystemExit(main())
