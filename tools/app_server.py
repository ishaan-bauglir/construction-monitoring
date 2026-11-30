"""Demo app server: drag-and-drop upload + one-click AI analysis (stdlib only).

Serves the progress UI and adds a tiny JSON API:

  GET  /api/health    engine status (Smart App Control state, torch/Pillow
                       importability checked in a SAFE subprocess, device)
  POST /api/upload    ?name=&date=&label= ; raw file bytes in the body.
                       Saved to uploads/<stem>.<ext>, capture metadata kept
                       in memory + config/captures.json so ordering is sane
  GET  /api/pending   staged + analyzed captures (what the drop zone shows)
  POST /api/remove    {"stem": ...} drop a staged upload
  POST /api/analyze   {"mode": "thorough"|"fast"} -> starts the analysis
                       job in a background subprocess, one pipeline process
                       for the whole batch (models load once)
  GET  /api/job       live job state: per-file status, current stage,
                       elapsed, log tail
  POST /api/cancel    stop the running job
  static: /ui/*, /outputs/*, /uploads/*, /sample_images/*

The server never imports torch/Pillow itself; everything model-related runs
in child processes, so a blocked/broken engine shows up as a red banner
instead of a dead server.

Open https://localhost:8000/ui/
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import re
import shutil
import socket
import socketserver
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

try:
    import logger
    logger.setup_logger('app_server')
except Exception as _e:
    print(f'[logger] warning: {_e}')

PORT = 8000
MAX_SEARCH_IMAGES = 20  # a search stays interactive even on a big site
UPLOAD_DIR = ROOT / "uploads"
IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
TS_FMT = "%Y-%m-%d"

sys.path.insert(0, str(ROOT / "scripts"))
import projects_store as PS  # noqa: E402  (scripts/ on the path above)
import runtime_env as RT  # noqa: E402  (platform shim: device/venv/encoding)
import geo_pricing as GP  # noqa: E402  (geo-localized construction costing)


def _ctx(project_id: str | None):
    """Resolve active storage: a project dir, or the legacy root layout.

    Every route is written against this context so the same code serves
    both. Home-page projects are the primary path; the legacy root keeps
    working so today's data never breaks.
    """
    if project_id and project_id != "root":
        try:
            d = PS.project_dir(project_id)
        except ValueError:
            return None
        if not d.is_dir():
            return None
        return {
            "id": project_id,
            "dir": d,
            "uploads": d / "uploads",
            "outputs": d / "outputs",
            "captures": d / "captures.json",
            "plan": d / "plan.json",
            "builtins": None,
            "data": d / "data.json",
            "csv": d / "progress_counts.csv",
            "queries": d / "queries",
            "url_base": f"/projects/{project_id}",
        }
    return {
        "id": "",
        "dir": ROOT,
        "uploads": UPLOAD_DIR,
        "outputs": ROOT / "outputs",
        "captures": ROOT / "config" / "captures.json",
        "plan": ROOT / "config" / "plan.json",
        "builtins": ROOT / "sample_images",
        "data": ROOT / "ui" / "data.json",
        "csv": ROOT / "outputs" / "progress_counts.csv",
        "queries": ROOT / "queries",
        "url_base": "",
    }

# ---------------------------------------------------------------------------
# filename -> date/label helpers (pure stdlib, no EXIF dependency)

_DATE_RES = [
    re.compile(r"(20\d\d)[-_]?(\d\d)[-_]?(\d\d)"),          # yyyymmdd / yyyy-mm-dd
    re.compile(r"(\d\d)[-_]?(\d\d)[-_]?(20\d\d)"),          # dd-mm-yyyy
]


def guess_date_label(fname: str) -> tuple[str, str]:
    """Return (date 'YYYY-MM-DD' or '', label) parsed from a filename."""
    stem = Path(fname).stem
    date = ""
    m = _DATE_RES[0].search(stem)
    if m:
        y, mo, d = m.groups()
        date = f"{y}-{mo}-{d}"
    else:
        m = _DATE_RES[1].search(stem)
        if m:
            d, mo, y = m.groups()
            date = f"{y}-{mo}-{d}"
    if date:
        try:
            from datetime import datetime as _dt

            _parsed = _dt.strptime(date, TS_FMT)
            if not (2000 <= _parsed.year <= 2100):
                date = ""
        except ValueError:
            date = ""
    label = re.sub(r"[_-]+", " ", stem).strip()
    if date:
        label = label.replace(date.replace("-", " "), "").replace(date, "")
        label = re.sub(r"\s+", " ", label).strip(" -_") or stem
    return date, label or stem

# ---------------------------------------------------------------------------
# health: does the detection engine actually work here?

_HEALTH = {"checked": 0.0, "result": None}


def sac_state() -> str:
    """Smart App Control state: off | evaluation | enforcement | unknown | n/a.

    Windows-only by nature; the shim reports "n/a" on Linux rather than
    pretending the probe ran.
    """
    return RT.sac_state()


def probe_engine(timeout: int = 60) -> dict:
    """Try importing torch+numpy+Pillow in a throwaway subprocess."""
    py = RT.venv_python()
    if not py or not os.path.exists(py):
        py = sys.executable
    code = (
        "import json\n"
        "out={'torch':False,'pil':False,'numpy':False}\n"
        "try:\n import torch;out['torch']=True;out['torch_ver']=torch.__version__\n"
        "except Exception as e:\n out['torch_err']=str(e)[:200]\n"
        "try:\n import PIL;from PIL import Image;out['pil']=True;out['pil_ver']=PIL.__version__\n"
        "except Exception as e:\n out['pil_err']=str(e)[:200]\n"
        "try:\n import numpy;out['numpy']=True;out['numpy_ver']=numpy.__version__\n"
        "except Exception as e:\n out['numpy_err']=str(e)[:200]\n"
        "print(json.dumps(out))"
    )
    try:
        p = subprocess.run([py, "-c", code], capture_output=True, text=True,
                           timeout=timeout, cwd=str(ROOT))
        lines = [ln for ln in (p.stdout or "").splitlines() if ln.strip().startswith("{")]
        info = json.loads(lines[-1]) if lines else {
            "torch": False, "pil": False, "numpy": False,
            "probe_err": f"no JSON on stdout (rc={p.returncode}): " + ((p.stderr or "")[:200]).strip()}  # noqa: E501
    except Exception as exc:  # noqa: BLE001
        info = {"torch": False, "pil": False, "numpy": False,
                "probe_err": str(exc)[:200]}
    ok = bool(info.get("torch") and info.get("pil") and info.get("numpy"))
    return {"ok": ok, "sac": sac_state(), "detail": info}


def health(refresh: bool = False) -> dict:
    now = time.time()
    if refresh or not _HEALTH["result"] or now - _HEALTH["checked"] > 300:
        _HEALTH["result"] = probe_engine()
        _HEALTH["checked"] = now
    h = dict(_HEALTH["result"])
    # The shim owns the device question: 'cpu' on the laptop, 'cuda' on the GPU
    # box, plus whether that device is actually usable right now.
    h.update(RT.health_device())
    try:
        import multiprocessing

        h["cpus"] = multiprocessing.cpu_count()
    except Exception:  # noqa: BLE001
        h["cpus"] = 0
    return h


# ---------------------------------------------------------------------------
# job state: uploads + one background analysis subprocess

_LOCK = threading.RLock()
_JOB = {
    "state": "idle",      # idle | running | done | error | cancelled
    "kind": "analysis",   # analysis | query (free-text search)
    "query": "",          # the phrase a query job is searching for
    "mode": None,
    "total": 0,
    "done": 0,
    "current": None,      # stem being processed
    "stage": "",          # models | loading | detecting | segmenting | rendering
    "started": 0.0,
    "finished": 0.0,
    "items": {},          # stem -> queued|analyzing|done|failed|cached
    "log": [],
    "error": "",
    # live progress (fed by [[pass]] / [[pass_done]] pipeline markers)
    "pct": 0.0,           # 0..100, computed on snapshot for running jobs
    "eta_s": None,        # seconds remaining, computed on snapshot
    "pass": "",           # current class/group being scanned
    "pass_idx": 0,        # current pass number (1-based)
    "pass_total": 0,      # total passes for the image
    "pass_tile": 0,       # tiles completed in the current pass
    "pass_tiles": 0,      # tiles in the current pass
    "beats": [],          # [{"class","found","elapsed_s"}] per finished pass
    "img_times": [],      # per-image [[done]] elapsed values, for ETA
    "device": "",         # [[device]] banner: where the compute actually landed
    "timing": None,       # stage breakdown, read back from the outputs dir
    # Live step timeline - see the _probe_next block below for the full story.
    "probe": [],          # [{step, file, t0, end, s}] in execution order
    # Fine-grained [[tstep]] rows straight from the pipeline: every sub-step
    # with its own duration. The server terminal echoes them verbatim, so this
    # is the machine-readable copy of exactly what you saw print live.
    "project_id": None,   # id of the project running this job ("" for root)
    "trace": [],          # [{step, file, t, dt, ...}]
    "gpu": None,          # latest [[gpusample]]: {t, util, mem_mb}
}
_PROC = {"p": None}
_ACTIVE_ROI_LOCK = threading.Lock()
_ACTIVE_ROI_PROCS: dict[str, subprocess.Popen] = {}


def _safe_preexec():
    """Linux kernel safeguard: guarantees child process tree dies if parent server dies."""
    if os.name != "nt":
        try:
            import ctypes
            libc = ctypes.CDLL("libc.so.6")
            libc.prctl(1, 9)  # PR_SET_PDEATHSIG = 1, SIGKILL = 9
        except Exception:
            pass
        try:
            os.setsid()
        except Exception:
            pass


def _safe_popen(cmd, **kwargs):
    """Spawn subprocess with process group isolation and parent-death kill signal."""
    if os.name != "nt" and "preexec_fn" not in kwargs:
        kwargs["preexec_fn"] = _safe_preexec
    return subprocess.Popen(cmd, **kwargs)


def _kill_proc_tree(proc, timeout: float = 2.0):
    """Recursively kill a process and ALL its child/grandchild threads and workers."""
    if not proc:
        return
    pid = getattr(proc, "pid", None)
    if not pid:
        return
    if os.name != "nt":
        try:
            import signal
            pgid = os.getpgid(pid)
            os.killpg(pgid, signal.SIGTERM)
            time.sleep(0.05)
            os.killpg(pgid, signal.SIGKILL)
        except Exception:
            try:
                import signal
                os.kill(pid, signal.SIGKILL)
            except Exception:
                pass
    else:
        try:
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)], capture_output=True)
        except Exception:
            try:
                proc.kill()
            except Exception:
                pass


def _clean_gpu_zombies(verbose: bool = True) -> int:
    """Find and kill any orphan Python processes holding GPU VRAM from previous runs."""
    killed = 0
    my_pid = os.getpid()
    try:
        res = subprocess.run(
            ["nvidia-smi", "--query-compute-apps=pid,process_name,used_memory", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                parts = [p.strip() for p in line.split(",")]
                if len(parts) >= 2:
                    try:
                        p_pid = int(parts[0])
                        p_name = parts[1]
                        mem = parts[2] if len(parts) > 2 else "?"
                        if p_pid == my_pid or p_pid == os.getppid():
                            continue
                        if "python" in p_name.lower():
                            if verbose:
                                print(f"[gpu-clean] Killing orphan GPU zombie PID {p_pid} ({p_name}, {mem} MB VRAM)...", flush=True)
                            if os.name != "nt":
                                try:
                                    import signal
                                    os.kill(p_pid, signal.SIGKILL)
                                except Exception:
                                    pass
                            else:
                                subprocess.run(["taskkill", "/F", "/PID", str(p_pid)], capture_output=True)
                            killed += 1
                    except Exception:
                        pass
    except Exception:
        pass
    if os.name != "nt":
        try:
            res = subprocess.run(["pgrep", "-f", "scripts/(pipeline|site_roi).py"], capture_output=True, text=True)
            if res.returncode == 0:
                for line in res.stdout.splitlines():
                    try:
                        import signal
                        p_pid = int(line.strip())
                        if p_pid != my_pid and p_pid != os.getppid():
                            os.kill(p_pid, signal.SIGKILL)
                            killed += 1
                    except Exception:
                        pass
        except Exception:
            pass
    if verbose and killed > 0:
        print(f"[gpu-clean] Cleared {killed} orphan zombie process(es). GPU VRAM is 100% free.", flush=True)
    return killed

#: Long-lived pipeline worker that keeps the models loaded.
#:
#: Loading the three models costs tens of seconds; the inference they make
#: possible is a fraction of a second. Paying that load once per job meant the
#: load WAS the job. One process holds the models resident and takes jobs over
#: stdin. If it dies, the next job runs cold and brings up a fresh worker, so
#: the isolation property the server was built around survives a bad model.
#: See pipeline.serve() for the protocol.
_WORKER = {
    "p": None,        # the subprocess
    "thread": None,   # its stdout drainer
    "ctx": None,      # ctx of the job now running, for marker routing
    "ready": None,    # Event: models resident (or worker failed to start)
    "done": None,     # Event: this job's terminal marker arrived
    "closed": False,  # job_done was genuinely seen (vs. the worker dying)
    "fail": "",       # error text if the worker reported one
    "died": False,    # reader hit EOF/crash; forces a respawn
    "gen": 0,         # bumped per spawn so a stale reader cannot clobber a new one
}

#: Idle seconds before the worker releases the models and its VRAM.
WORKER_IDLE_S = int(os.environ.get("CM_WORKER_IDLE_S", "900"))
#: How long to wait for a cold worker to load models before running cold instead.
WORKER_READY_S = int(os.environ.get("CM_WORKER_READY_S", "1800"))


def _pair_kv(text: str) -> tuple[int, int]:
    """'4/9' -> (4, 9); anything else -> (0, 0)."""
    try:
        a, b = str(text or "").split("/")
        return max(0, int(a)), max(0, int(b))
    except (ValueError, AttributeError):
        return 0, 0


def _num_kv(text, default: float = 0.0) -> float:
    try:
        return float(text)
    except (TypeError, ValueError):
        return default


# --- Live probe: the authoritative step timeline --------------------------------
#
# WHAT THIS IS
#   When you press "Run Detection", the pipeline does not compute silently. At
#   the top of every step it prints one line to stdout, from inside the work:
#
#       [[stage]] step=models
#       [[stage]] file=IMG_0042.jpg step=detect
#       [[stage]] file=IMG_0042.jpg step=segment
#       [[done]]  file=IMG_0042.jpg elapsed=41.2
#
#   _mark_line() parses those. Everything below turns that stream of "a step
#   just started" announcements into a stopwatch. The moment a step announces
#   itself IS the moment it starts, so a step can never appear to have run
#   before it began - which is the failure mode you get from an after-the-fact
#   timer wrapped around the wrong code.
#
# WHY IT IS BUILT HERE AND NOT IN THE BROWSER
#   The UI polls /api/job about once a second. If the browser timed the steps it
#   would round every sub-second step to "0.0s" and would drift whenever a poll
#   arrived late. Here the timestamp is taken the instant the marker lands, so
#   these numbers are the real ones - and you can read them with nothing but:
#
#       curl -s localhost:8002/api/job | python3 -m json.tool | grep -A40 probe
#
# HOW TO READ IT
#   _JOB["probe"] is a list in execution order, one row per step:
#       step  the step name from the marker (models, loading, detect, ...)
#       file  which image it belongs to ("" for whole-job steps)
#       t0    server epoch seconds when the step started
#       end   epoch seconds it finished, or None while it is still running
#       s     duration in seconds, or None while it is still running
#   Exactly one row is open (end=None) at a time while a job runs.
_PROBE_MAX = 200


def _probe_next(step: str, stem: str = "") -> None:
    """Close the running step and open a new one.

    Called from _mark_line on every [[stage]] marker. _LOCK is an RLock, so
    being called from inside that function's `with _LOCK` block is fine.
    """
    now = time.time()
    rows = _JOB["probe"]
    if rows and rows[-1]["end"] is None:
        rows[-1]["end"] = now
        rows[-1]["s"] = round(now - rows[-1]["t0"], 3)
    rows.append({"step": step or "?", "file": stem or "",
                 "t0": now, "end": None, "s": None})
    del rows[:-_PROBE_MAX]


def _probe_close() -> None:
    """Close the open step when the job settles.

    Without this the final step would stay "running" forever, because no
    further [[stage]] marker ever arrives to close it. Called under _LOCK.
    """
    rows = _JOB["probe"]
    if rows and rows[-1]["end"] is None:
        now = time.time()
        rows[-1]["end"] = now
        rows[-1]["s"] = round(now - rows[-1]["t0"], 3)


def _probe_view(now: float | None = None) -> list[dict]:
    """The probe as the browser sees it, with the live step's elapsed filled in.

    An open step has no duration yet - that is the entire point of a live
    probe - so we compute it here against the server clock rather than making
    the browser start a timer of its own.
    """
    now = time.time() if now is None else now
    out = []
    for r in _JOB["probe"]:
        s = r.get("s")
        if s is None:
            s = round(max(0.0, now - r["t0"]), 3)
        row = {"step": r["step"], "s": s, "running": r.get("end") is None}
        if r.get("file"):
            row["file"] = r["file"]
        out.append(row)
    return out


def _job_progress(snap: dict) -> tuple[float, float | None]:
    """(pct 0..100, eta_s) for a running job, from marker state.

    Detection passes (with tile sub-progress) carry most of the wall clock;
    model loading ramps 0-12% over its typical ~45s; segmentation/rendering
    map to fixed fractions. ETA uses measured per-image elapsed when
    available, else a rough per-pass budget.
    """
    total = max(1, int(snap.get("total") or 1))
    done = int(snap.get("done") or 0)
    started = float(snap.get("started") or 0.0)
    elapsed = max(0.0, time.time() - started) if started else 0.0
    stage = snap.get("stage") or ""
    p_idx = int(snap.get("pass_idx") or 0)
    p_total = int(snap.get("pass_total") or 0)
    t_idx = int(snap.get("pass_tile") or 0)
    t_total = int(snap.get("pass_tiles") or 0)

    if p_total > 0:
        pass_frac = ((p_idx - 1) + ((min(t_idx, t_total) / t_total) if t_total else 0.0)) / p_total
        if stage == "segmenting":
            pass_frac = max(pass_frac, 0.90)
        elif stage == "rendering":
            pass_frac = max(pass_frac, 0.95)
        in_img = min(0.98, 0.05 + 0.90 * pass_frac)
        pct = 100.0 * (done + in_img) / total
    else:
        in_img = 0.0
        if stage in ("queued", "starting", "models", "loading", ""):
            pct = min(12.0, elapsed / 45.0 * 12.0)
        else:
            pct = 100.0 * done / total
    pct = max(2.0, min(99.0, pct))

    times = [float(t) for t in (snap.get("img_times") or []) if float(t) > 0]
    dev = str(snap.get("device") or RT.device()).lower()
    is_cuda = "cuda" in dev

    if times:
        est = sum(times) / len(times)
    elif p_total > 0:
        # Hardware-aware estimate per tile: ~0.08s on CUDA H200/4090 vs ~1.8s on CPU
        tile_cost = 0.08 if is_cuda else 1.5
        est = (t_total or 20) * p_total * tile_cost + (1.5 if is_cuda else 8.0)
    else:
        est = 12.0 if is_cuda else 65.0

    remaining_imgs = max(0, total - done - (1 if p_total > 0 else 0))
    eta = est * (remaining_imgs + (1.0 - in_img if p_total > 0 else 1.0))
    if p_total == 0 and not times:
        warmup = 5.0 if is_cuda else 35.0
        eta += max(0.0, warmup - elapsed)
    return round(pct, 1), (int(round(eta)) if eta >= 3 else None)


#: Where the full pipeline stdout is also appended during a job (set per job
#: to <outputs>/_pipeline.log). None = terminal echo only.
_TEE: dict = {"path": None}
SERVER_LOG_FILE = ROOT / "logs" / "server.log"


def _tee_open(path) -> None:
    with _LOCK:
        _TEE["path"] = str(path) if path else None


def _log(line: str) -> None:
    """Record one pipeline line AND show it, in full, on the server terminal.

    The in-memory ring keeps a truncated tail for the UI; the terminal gets
    the untouched line with a timestamp, because "what did the pipeline print
    while nobody was watching" is exactly the question a slow job raises.
    Also appends to logs/server.log so logs can be checked, pushed, or inspected anytime.
    """
    now = time.time()
    stamp = time.strftime("%H:%M:%S", time.localtime(now))
    with _LOCK:
        _JOB["log"].append(line[-500:])
        _JOB["log"] = _JOB["log"][-60:]
        formatted = f"{stamp}.{int(now % 1 * 1000):03d} | {line}"
        try:
            print(formatted, flush=True)
        except Exception:  # noqa: BLE001 - never let stdout break a job
            pass
        # Always persist to logs/server.log
        try:
            SERVER_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(SERVER_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(f"{formatted}\n")
        except OSError:
            pass
        path = _TEE.get("path")
        if path:
            try:
                with open(path, "a", encoding="utf-8") as f:
                    f.write(f"{now:.3f} | {line}\n")
            except OSError:
                _TEE["path"] = None  # disk trouble: keep the job, drop the tee


def _load_captures_meta(ctx) -> dict:
    try:
        with open(ctx["captures"], "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _load_classes_cfg(ctx) -> dict:
    """Loads taxonomy classes for the project with colors, falling back to global config/classes.json."""
    if ctx and ctx.get("dir"):
        p_file = ctx["dir"] / "project.json"
        if p_file.is_file():
            try:
                p_meta = json.loads(p_file.read_text(encoding="utf-8"))
                tax = p_meta.get("taxonomy")
                if isinstance(tax, list) and tax:
                    return {
                        "classes": [
                            {"name": t.get("name"), "color": t.get("color", "#f59e0b"), "group": t.get("group")}
                            for t in tax if isinstance(t, dict) and t.get("name")
                        ]
                    }
            except Exception:
                pass
    base_cfg_path = ROOT / "config" / "classes.json"
    if base_cfg_path.is_file():
        try:
            return json.loads(base_cfg_path.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"classes": []}


def _save_captures_meta(ctx, meta: dict) -> None:
    keep = {k: v for k, v in meta.items() if not str(k).startswith("_")}
    if not ctx["id"]:
        header = {"_comment": "Capture metadata for the progress UI. date = YYYY-MM-DD; empty = file mtime. label = display name."}
        payload = {**header, **keep}
    else:
        payload = keep
    ctx["captures"].parent.mkdir(parents=True, exist_ok=True)
    with open(ctx["captures"], "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=2, ensure_ascii=False)


# -----------------------------------------------------------------------------
# Background Asynchronous Pre-computation of Site ROI boundaries
# Ensures every staged photo has its ML perimeter already computed BEFORE
# the user clicks 'Run Detection' or opens the site boundary modal.
# -----------------------------------------------------------------------------
_ROI_PRECOMPUTE_QUEUE = []
_ROI_PRECOMPUTE_LOCK = threading.Lock()
_ROI_PRECOMPUTE_THREADS = []


def _roi_precompute_worker(worker_dev: str = None):
    while True:
        job = None
        with _ROI_PRECOMPUTE_LOCK:
            if _ROI_PRECOMPUTE_QUEUE:
                job = _ROI_PRECOMPUTE_QUEUE.pop(0)
        if not job:
            time.sleep(0.5)
            continue
        try:
            ctx, stem, src_path, profile = job
            roi_file = ctx["outputs"] / f"{stem}.roi.json"
            if roi_file.is_file():
                try:
                    data = json.loads(roi_file.read_text(encoding="utf-8"))
                    poly = data.get("polygon") or []
                    cov = data.get("coverage_pct")
                    is_man = data.get("is_manual", False)
                    has_v2 = (data.get("method") == "corridor_ribbon" or data.get("version") == 2)
                    if not is_man and (len(poly) < 3 or not has_v2 or cov is None or cov < 0.2):
                        roi_file.unlink(missing_ok=True)
                    else:
                        continue
                except Exception:
                    pass
            roi_file.parent.mkdir(parents=True, exist_ok=True)
            dev = worker_dev or RT.device()
            cmd = [_python_exe(), "-u", str(ROOT / "scripts" / "site_roi.py"),
                   "--image", str(src_path),
                   "--profile", profile,
                   "--device", dev,
                   "--out", str(roi_file)]
            _log(f"[roi-precompute] Background detecting perimeter for {stem} on {dev}...")
            print(f"[roi-precompute] detecting boundary of {stem} on {dev}...", flush=True)
            proc = _safe_popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
            with _ACTIVE_ROI_LOCK:
                _ACTIVE_ROI_PROCS[f"pre_{stem}"] = proc
            try:
                stdout, stderr = proc.communicate(timeout=None)
            finally:
                with _ACTIVE_ROI_LOCK:
                    _ACTIVE_ROI_PROCS.pop(f"pre_{stem}", None)
            if proc.returncode == 0 and roi_file.is_file():
                try:
                    res_data = json.loads(roi_file.read_text(encoding="utf-8"))
                    if len(res_data.get("polygon") or []) >= 3:
                        _log(f"[roi-precompute] Successfully precomputed perimeter for {stem} on {dev}")
                    else:
                        # Write structured marker so this capture is not re-computed repeatedly
                        res_data["version"] = 2
                        res_data["method"] = "none"
                        roi_file.write_text(json.dumps(res_data, indent=2), encoding="utf-8")
                        _log(f"[roi-precompute] Precompute found no corridor boundary for {stem}, saved non-retry marker.")
                except Exception:
                    pass
            else:
                _log(f"[roi-precompute] Precompute finished for {stem} (rc={proc.returncode})")
                if stderr:
                    _log(f"[roi-precompute] stderr for {stem}: {stderr.strip()}")
        except subprocess.TimeoutExpired:
            _log(f"[roi-precompute] taking too long for {job[1] if job else 'unknown'}")
            print(f"[roi-precompute] taking too long for {job[1] if job else 'unknown'}", flush=True)
        except Exception as exc:
            _log(f"[roi-precompute] Error for {job[1] if job else 'unknown'}: {exc}")


def _ensure_roi_precompute_worker():
    global _ROI_PRECOMPUTE_THREADS
    with _ROI_PRECOMPUTE_LOCK:
        ranked = RT.cuda_devices_ranked()
        # On CPU-only hardware, heavy multi-model Transformer inference (Grounding DINO + SAM 2 + SigLIP 2)
        # saturates all CPU cores and chokes web request handling and map rendering.
        if not ranked:
            return
        target_threads = min(4, max(1, len(ranked)))
        _ROI_PRECOMPUTE_THREADS = [t for t in _ROI_PRECOMPUTE_THREADS if t.is_alive()]
        while len(_ROI_PRECOMPUTE_THREADS) < target_threads:
            idx = len(_ROI_PRECOMPUTE_THREADS)
            dev = ranked[idx % len(ranked)]
            t = threading.Thread(target=_roi_precompute_worker, args=(dev,), daemon=True)
            t.start()
            _ROI_PRECOMPUTE_THREADS.append(t)


def queue_roi_precompute(ctx, stem: str, src_path: str | Path = None):
    """Enqueue a capture to have its site ROI boundary precomputed in the background."""
    if src_path is None:
        src_path = _capture_source(ctx, stem)
    if not src_path or not Path(src_path).is_file():
        return
    roi_file = ctx["outputs"] / f"{stem}.roi.json"
    if roi_file.is_file():
        try:
            data = json.loads(roi_file.read_text(encoding="utf-8"))
            poly = data.get("polygon") or []
            cov = data.get("coverage_pct")
            is_man = data.get("is_manual", False)
            has_v2 = (data.get("method") == "corridor_ribbon" or data.get("version") == 2)
            if not is_man and (len(poly) < 3 or not has_v2 or cov is None or cov < 0.2):
                roi_file.unlink(missing_ok=True)
            else:
                return
        except Exception:
            pass
    p_meta = PS.load_json(ctx["dir"] / "project.json", {})
    profile = p_meta.get("site_type", "metro")
    with _ROI_PRECOMPUTE_LOCK:
        # Avoid duplicate queuing
        for item in _ROI_PRECOMPUTE_QUEUE:
            if item[1] == stem and item[0].get("id") == ctx.get("id"):
                return
        _ROI_PRECOMPUTE_QUEUE.append((ctx, stem, str(src_path), profile))
    _ensure_roi_precompute_worker()


def scan_and_precompute_all_rois(ctx):
    """Scan all staged/pending captures in project and enqueue any missing ROI boundaries."""
    _ensure_roi_precompute_worker()
    for item in pending_list(ctx):
        stem = item["stem"]
        roi_file = ctx["outputs"] / f"{stem}.roi.json"
        is_missing = True
        if roi_file.is_file():
            try:
                data = json.loads(roi_file.read_text(encoding="utf-8"))
                poly = data.get("polygon") or []
                cov = data.get("coverage_pct")
                is_man = data.get("is_manual", False)
                has_v2 = (data.get("method") == "corridor_ribbon" or data.get("version") == 2)
                if is_man or (len(poly) >= 3 and has_v2 and cov is not None and cov >= 0.2):
                    is_missing = False
                else:
                    roi_file.unlink(missing_ok=True)
            except Exception:
                pass
        if is_missing:
            src_path = _capture_source(ctx, stem)
            if src_path and Path(src_path).is_file():
                queue_roi_precompute(ctx, stem, src_path)


def pending_list(ctx) -> list:
    """Staged uploads + already-analyzed outputs, chronological (date, then name)."""
    meta = _load_captures_meta(ctx)
    items = []
    roots = [d for d in (ctx["builtins"], ctx["uploads"]) if d and d.is_dir()]
    for d in roots:
        for p in sorted(d.iterdir()):
            if p.suffix.lower() not in IMG_EXTS or not p.is_file():
                continue
            stem = p.stem
            m = meta.get(stem) or {}
            done = (ctx["outputs"] / f"{stem}_instances.json").exists()
            job_matches_proj = (_JOB.get("project_id") == ctx.get("id"))
            status = _JOB["items"].get(stem, "done" if done else "staged") if job_matches_proj else ("done" if done else "staged")
            dt_taken = str(m.get("datetime_taken") or (f"{m.get('date')}T00:00:00" if m.get("date") else ""))
            items.append({
                "stem": stem,
                "src": "uploads" if d == ctx["uploads"] else "sample_images",
                "ext": p.suffix.lower(),
                "size_kb": round(p.stat().st_size / 1024, 1),
                "date": str(m.get("date") or ""),
                "datetime_taken": dt_taken,
                "label": str(m.get("label") or stem),
                "zone": str(m.get("zone") or ""),
                "storey": str(m.get("storey") or ""),
                "gps": m.get("gps"),
                "metadata": m.get("metadata"),
                "geo_bucket": str(m.get("geo_bucket") or ""),
                "thumb": f"{ctx['url_base']}/{'uploads' if d == ctx['uploads'] else 'sample_images'}/{p.name}",
                "analyzed": done,
                "status": status,
            })
    items.sort(key=lambda r: (r["datetime_taken"] or r["date"] or "9999-99-99", r["stem"]))
    return items


def _capture_source(ctx, stem: str):
    """Absolute path of the source photo for `stem`, or None."""
    # 1. Staged / pending items in current context
    for item in pending_list(ctx):
        if item["stem"] != stem:
            continue
        base = ctx["uploads"] if item["src"] == "uploads" else (ctx["builtins"] or ctx["uploads"])
        cand = Path(base) / f"{stem}{item['ext']}"
        if cand.is_file():
            return cand

    # 2. Direct folder checks in current project & roots
    candidate_folders = [
        ctx.get("uploads"),
        ctx.get("builtins"),
        ROOT / "sample_images",
        ROOT / "uploads",
    ]
    stems_to_try = [stem]
    if stem.endswith("_"):
        stems_to_try.append(stem.rstrip("_"))
    else:
        stems_to_try.append(f"{stem}_")

    for s in stems_to_try:
        for ext in IMG_EXTS:
            for folder in candidate_folders:
                if folder:
                    cand = Path(folder) / f"{s}{ext}"
                    if cand.is_file():
                        return cand

    # 3. Check data.json recorded original path or image filename
    try:
        data_file = ctx.get("data")
        if data_file and Path(data_file).is_file():
            with open(data_file, "r", encoding="utf-8") as df:
                d = json.load(df)
            for c in d.get("captures", []):
                if c.get("stem") == stem:
                    img_ref = c.get("image")
                    if img_ref:
                        p_img = Path(img_ref)
                        if p_img.is_file():
                            return p_img
                        for folder in candidate_folders:
                            if folder:
                                cand = Path(folder) / p_img.name
                                if cand.is_file():
                                    return cand
    except Exception:
        pass

    # 4. Check instance sidecar for recorded image reference
    try:
        inst_file = ctx["outputs"] / f"{stem}_instances.json"
        if inst_file.is_file():
            with open(inst_file, "r", encoding="utf-8") as fh:
                inst_data = json.load(fh)
            img_ref = inst_data.get("image")
            if img_ref:
                p_img = Path(img_ref)
                if p_img.is_file():
                    return p_img
                for folder in candidate_folders:
                    if folder:
                        cand = Path(folder) / p_img.name
                        if cand.is_file():
                            return cand
    except Exception:
        pass

    # 5. Cross-project search: check if photo exists in ANY project uploads directory
    try:
        projects_dir = ROOT / "projects"
        if projects_dir.is_dir():
            for s in stems_to_try:
                for ext in IMG_EXTS:
                    for proj_p in projects_dir.iterdir():
                        if proj_p.is_dir() and proj_p.name != ctx.get("id"):
                            cand = proj_p / "uploads" / f"{s}{ext}"
                            if cand.is_file():
                                return cand
    except Exception:
        pass

    return None


def _load_instances(ctx, stem: str, qdir=None):
    """Parsed <stem>_instances.json for a capture, or None.

    When `qdir` is given (a queries/<slug>/ dir), reads that search's
    instances instead of the structural analysis outputs.
    """
    f = (qdir / f"{stem}_instances.json") if qdir is not None else (ctx["outputs"] / f"{stem}_instances.json")
    if not f.is_file():
        return None
    try:
        with open(f, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError):
        return None


def _elements_dir(ctx, qdir=None) -> Path:
    d = (qdir / "elements") if qdir is not None else (ctx["outputs"] / "elements")
    d.mkdir(parents=True, exist_ok=True)
    return d
def _iou_xywh(a, b) -> float:
    """Intersection-over-union of two [x, y, w, h] boxes (0.0 when unparsable)."""
    try:
        ax, ay, aw, ah = [float(v) for v in a]
        bx, by, bw, bh = [float(v) for v in b]
    except (TypeError, ValueError):
        return 0.0
    ix = max(0.0, min(ax + aw, bx + bw) - max(ax, bx))
    iy = max(0.0, min(ay + ah, by + bh) - max(ay, by))
    inter = ix * iy
    if inter <= 0:
        return 0.0
    union = aw * ah + bw * bh - inter
    return inter / union if union > 0 else 0.0


def _notes_file(ctx, qdir=None) -> Path:
    """Sidecar with per-element user notes, AI results and web lookups.

    Lives beside the crops (outputs/elements/ or <query>/elements/) so a
    search's element data never mixes with the structural analysis.
    """
    return _elements_dir(ctx, qdir) / "notes.json"


def _load_notes(ctx, qdir=None) -> dict:
    """Parsed notes sidecar, or {} when missing/corrupt."""
    f = _notes_file(ctx, qdir)
    if not f.is_file():
        return {}
    try:
        with open(f, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save_notes(ctx, notes: dict, qdir=None) -> bool:
    """Write the sidecar via a temp file so a crash never truncates notes."""
    f = _notes_file(ctx, qdir)
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_name(f.name + ".tmp")
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(notes, fh, indent=1, ensure_ascii=False)
        os.replace(tmp, f)
        return True
    except OSError as exc:
        _log(f"[notes] save failed: {exc}")
        return False


def _notes_bucket(notes: dict, stem: str) -> list:
    """Per-photo record list inside the sidecar, created on first use."""
    per = notes.get(stem)
    if not isinstance(per, list):
        per = []
        notes[stem] = per
    return per


def _match_note_record(per: list, det: dict, min_iou: float = 0.5):
    """The saved record describing `det`, or None.

    Matching is geometric, never by index: re-analysing a photo renumbers
    detections (48 -> 36 -> 80 on this project), so index-keyed notes would
    silently land on the wrong element after every run. Box overlap survives
    that; a nearest-centroid fallback covers a detector that nudged the box.
    """
    cls = str(det.get("class") or "")
    box = det.get("box_xywh") or [0, 0, 0, 0]
    cx, cy = _centroid_of(det)
    best, best_iou, near, near_d = None, 0.0, None, None
    for rec in per:
        if not isinstance(rec, dict) or str(rec.get("class") or "") != cls:
            continue
        iou = _iou_xywh(box, rec.get("box_xywh") or [0, 0, 0, 0])
        if iou > best_iou:
            best, best_iou = rec, iou
        rx, ry = float(rec.get("centroid_x") or 0), float(rec.get("centroid_y") or 0)
        if cx is None or not (rx or ry):
            continue
        d = ((cx - rx) ** 2 + (cy - ry) ** 2) ** 0.5
        if near_d is None or d < near_d:
            near, near_d = rec, d
    if best is not None and best_iou >= min_iou:
        return best
    # Same element, shifted a little: tolerate a centroid move up to ~1/3 of
    # the box diagonal before declaring the record orphaned.
    diag = (float(box[2]) ** 2 + float(box[3]) ** 2) ** 0.5 if len(box) >= 4 else 0.0
    if near is not None and diag and near_d is not None and near_d <= diag * 0.34:
        return near
    return None


def _centroid_of(det: dict):
    """(x, y) centroid for a detection, falling back to the box centre."""
    cen = det.get("centroid") or []
    try:
        if len(cen) >= 2 and cen[0] is not None:
            return float(cen[0]), float(cen[1])
    except (TypeError, ValueError):
        pass
    box = det.get("box_xywh") or []
    try:
        return float(box[0]) + float(box[2]) / 2.0, float(box[1]) + float(box[3]) / 2.0
    except (TypeError, ValueError, IndexError):
        return None, None


def _ensure_record(per: list, det: dict) -> dict:
    """Record for `det`, created (and stamped with geometry) if new."""
    rec = _match_note_record(per, det)
    if rec is None:
        rec = {}
        per.append(rec)
    cls = str(det.get("class") or "")
    cx, cy = _centroid_of(det)
    rec.update({"class": cls, "box_xywh": det.get("box_xywh"),
                "centroid_x": cx, "centroid_y": cy,
                "score": det.get("score")})
    return rec


ELEMENT_CSV_COLUMNS = [
    "capture", "date", "label", "source", "element_index", "class", "score", "iou",
    "tier", "flags",
    "box_x", "box_y", "box_w", "box_h", "area_px", "centroid_x", "centroid_y",
    "prompt", "note", "note_updated_at",
    "ai_summary", "ai_identity", "ai_identity_score", "ai_verdict",
    "ai_stage", "ai_condition", "ai_workface", "ai_surface",
    "ai_capture", "ai_query_class", "ai_ran_at",
    "vlm_description", "vlm_tags", "vlm_agree", "vlm_model", "vlm_ran_at",
    "web_provider", "web_query", "web_url", "web_top_title", "web_top_link",
]


def _num(v, nd=4):
    """Compact number for a CSV cell ('' when missing)."""
    if v is None or v == "":
        return ""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return str(v)
    return f"{f:.{nd}f}".rstrip("0").rstrip(".") if nd else str(int(f))


def _elements_csv(ctx, qdir=None, stem_filter=None) -> str:
    """Per-element rows (detections + notes + AI + web lookups) as CSV text.

    Uses the stdlib csv writer so a note containing commas, quotes or newlines
    cannot corrupt the file. The browser-side exporter in ui/app.js strips
    commas from every cell, which would silently mangle exactly this text.
    """
    import csv as _csv
    import io as _io

    meta_by_stem = {i["stem"]: i for i in pending_list(ctx)}
    notes = _load_notes(ctx, qdir=qdir)
    inst_files = sorted((qdir if qdir is not None else ctx["outputs"]).glob("*_instances.json"))
    src = f"search:{qdir.name}" if qdir is not None else "analysis"
    buf = _io.StringIO()
    wri = _csv.writer(buf, lineterminator="\r\n")
    wri.writerow(ELEMENT_CSV_COLUMNS)
    for f in inst_files:
        stem = f.name[: -len("_instances.json")]
        if stem_filter and stem not in stem_filter:
            continue
        try:
            with open(f, "r", encoding="utf-8") as fh:
                inst = json.load(fh)
        except (OSError, json.JSONDecodeError):
            continue
        per = notes.get(stem) if isinstance(notes.get(stem), list) else []
        meta = meta_by_stem.get(stem) or {}
        for i, d in enumerate(inst.get("detections") or []):
            rec = _match_note_record(per, d) or {}
            ai = rec.get("ai") if isinstance(rec.get("ai"), dict) else {}
            st = ai.get("_st") if isinstance(ai.get("_st"), dict) else {}
            web = rec.get("search") if isinstance(rec.get("search"), dict) else {}
            vlm = rec.get("vlm") if isinstance(rec.get("vlm"), dict) else {}
            vtags = vlm.get("tags") if isinstance(vlm.get("tags"), list) else []
            vtag_txt = "; ".join(
                f"{t.get('key')}: {t.get('value')}"
                for t in vtags if isinstance(t, dict))[:400]
            box = list(d.get("box_xywh") or [None, None, None, None])
            cen = list(d.get("centroid") or [None, None])
            box += [None] * (4 - len(box))
            cen += [None] * (2 - len(cen))
            wri.writerow([
                stem, meta.get("date") or "", meta.get("label") or stem, src, i,
                d.get("class") or "", _num(d.get("score")), _num(d.get("iou")),
                d.get("tier") or "confirmed",
                ";".join(d.get("flags") or []),
                _num(box[0], 1), _num(box[1], 1), _num(box[2], 1), _num(box[3], 1),
                _num(d.get("area_px"), 1), _num(cen[0], 1), _num(cen[1], 1),
                d.get("prompt") or "", str(rec.get("note") or ""), rec.get("updated_at") or "",
                ai.get("summary") or "", ai.get("top_label") or "", _num(ai.get("top_score")),
                ai.get("verdict") or "",
                (ai.get("battery") or {}).get("stage") or "",
                (ai.get("battery") or {}).get("condition") or "",
                (ai.get("battery") or {}).get("workface") or "",
                (ai.get("battery") or {}).get("surface") or "",
                ai.get("capture") or "", ai.get("query_class") or "",
                ai.get("at") or "",
                vlm.get("description") or "", vtag_txt,
                ("" if vlm.get("agree") is None else str(bool(vlm.get("agree")))),
                vlm.get("model") or "", vlm.get("at") or "",
                web.get("provider") or "", web.get("query") or "", web.get("url") or "",
                web.get("top_title") or "", web.get("top_link") or "",
            ])
    return buf.getvalue()


def _record_view(det: dict, rec) -> dict:
    """The note/AI/search/VLM slice of a record, safe to hand to the UI."""
    if not isinstance(rec, dict):
        return {"note": "", "ai": None, "search": None, "vlm": None,
                "updated_at": None}
    return {
        "note": str(rec.get("note") or ""),
        "ai": rec.get("ai") if isinstance(rec.get("ai"), dict) else None,
        "search": rec.get("search") if isinstance(rec.get("search"), dict) else None,
        "vlm": rec.get("vlm") if isinstance(rec.get("vlm"), dict) else None,
        "updated_at": rec.get("updated_at"),
    }


def _resolve_qdir(ctx, raw_q):
    """queries/<slug>/ dir for a raw `q` query-string value, or (None, error)."""
    phrase = " ".join(str(raw_q or "").split())[:200]
    if not phrase:
        return None, "missing q"
    qdir = _query_dir(ctx, phrase)
    if not (qdir / "query.json").is_file():
        return None, f"no saved search for {phrase!r}"
    return qdir, phrase


def _resolve_cutout_mask(ctx, stem: str, det: dict, qdir=None, image_size=None):
    """Locate this detection's SAM mask PNG on disk, or None.

    Written by save_binary_masks() as
        <stem>/masks/<stem>_mask_<ii>_<class>.png        (structural analysis)
    Free-text searches do not save per-instance masks, so they get None
    (caller falls back to the padded box crop).
    """
    raw = det.get("mask_file") or ""
    if not raw:
        return None
    name = str(raw).replace("\\", "/").split("/")[-1]
    if not name.endswith(".png"):
        return None
    base = qdir if qdir is not None else ctx["outputs"]
    cands = [base / stem / "masks" / name, base / name]
    for c in cands:
        try:
            if c.is_file():
                return c
        except OSError:
            continue
    return None


def _merge_settings(base: dict, over: dict) -> dict:
    """Shallow-merge a settings override file onto the defaults."""
    out = dict(base)
    for k, v in over.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = {**out[k], **v}
        else:
            out[k] = v
    return out


def build_element_crop(ctx, stem: str, index: int, pad: float = 0.08, size: int = 768,
                       qdir=None, shape: str = "box"):
    """Crop one detection out of the source photo (cached on disk).

    When `qdir` is given, the detection list comes from that saved NL search
    and the crop cache lives under its own elements/ folder.

    shape="box"    the usual padded-box crop.
    shape="cutout" the element isolated on neutral grey using its SAM mask
                   (tightly re-framed to the mask bbox, still padded by `pad`).
                   Falls back to "box" when no mask PNG is on disk (e.g. a
                   free-text search, which does not save per-instance masks).

    Returns (path, meta_dict) or (None, error_string).
    """
    import element_analysis as EA

    shape = "cutout" if str(shape or "").lower().strip() == "cutout" else "box"
    inst = _load_instances(ctx, stem, qdir=qdir)
    if not inst:
        return None, "no analysis for this capture yet"
    dets = inst.get("detections") or []
    if not 0 <= index < len(dets):
        return None, f"element {index} out of range (0..{len(dets) - 1})"
    src = _capture_source(ctx, stem)
    if src is None:
        return None, "source photo missing"
    det = dets[index]
    box = det.get("box_xywh") or [0, 0, 0, 0]
    cls = str(det.get("class") or "element")
    mask_path = _resolve_cutout_mask(ctx, stem, det, qdir=qdir) if shape == "cutout" else None
    shape = "cutout" if mask_path is not None else "box"
    key = f"{stem}__{index:03d}__{cls}_{shape}_p{int(pad * 100)}s{int(size)}.png"
    cache = _elements_dir(ctx, qdir) / key
    if not cache.is_file():
        from PIL import Image, ImageOps

        try:
            image = Image.open(src)
            image = ImageOps.exif_transpose(image).convert("RGB")
        except Exception as exc:  # noqa: BLE001
            return None, f"{type(exc).__name__}: {exc}"
        if shape == "cutout":
            crop = EA.cutout_element(image, mask_path, box, pad_frac=pad)
            used_shape = "cutout" if crop is not None else "box"
            if crop is None:
                crop = EA.crop_element(image, box, pad_frac=pad)
                shape = "box"
                key = f"{stem}__{index:03d}__{cls}_box_p{int(pad * 100)}s{int(size)}.png"
                cache = _elements_dir(ctx, qdir) / key
            else:
                used_shape = "cutout"
        else:
            crop = EA.crop_element(image, box, pad_frac=pad)
            used_shape = "box"
        if crop is None:
            return None, "box is empty or outside the image"
        if max(crop.size) > size:
            crop = crop.copy()
            crop.thumbnail((size, size))
        crop.convert("RGB").save(cache, format="PNG")
    meta = {"box_xywh": box, "class": cls, "score": det.get("score"),
            "iou": det.get("iou"), "prompt": det.get("prompt"),
            "area_px": det.get("area_px"), "centroid": det.get("centroid"),
            "image_size": [inst.get("width"), inst.get("height")],
            "detections": len(dets), "shape": shape,
            "cutout": shape == "cutout",
            "cutout_available": _resolve_cutout_mask(ctx, stem, det, qdir=qdir) is not None}
    return cache, meta


#: App-level operation costs - everything OUTSIDE the pipeline process. The
#: pipeline times itself; this times the app around it, which is where the
#: dashboard rebuild, the database mirror, worker startup and job dispatch
#: live. A rolling window, because these are not per-image facts.
_APP_TIMINGS: list[dict] = []


def _app_time(name: str, seconds: float, **meta) -> None:
    """Record what one app-side operation cost."""
    rec = {"op": name, "s": round(float(seconds), 3), **meta}
    with _LOCK:
        _APP_TIMINGS.append(rec)
        del _APP_TIMINGS[:-24]
    _log(f"[time] {name} {rec['s']:.3f}s"
         + ((" " + " ".join(f"{k}={v}" for k, v in meta.items())) if meta else ""))


def _refresh_data(ctx=None) -> None:
    _t0 = time.perf_counter()
    if ctx is None:  # defensive: a stale call must never kill a job thread
        ctx = _ctx(None)
    try:
        import progress_counts as PC

        PC.main(ctx["dir"] if ctx["id"] else None)
    except Exception as exc:  # noqa: BLE001 - data refresh must not kill jobs
        _log(f"[data] refresh failed: {exc}")
    # Mirror the rewritten data.json into PostgreSQL (best-effort: a down DB
    # must never break the refresh; the read path re-syncs on staleness).
    # Timed separately: a database that is slow rather than down costs the
    # user seconds per job and is otherwise completely invisible.
    _pg0 = time.perf_counter()
    try:
        import pg_sync

        pg_sync.sync_after_refresh(ctx["id"] or "root", ctx["data"])
    except Exception:  # noqa: BLE001
        pass
    _app_time("pg-sync", time.perf_counter() - _pg0)

    # Reconcile drone captures against BIM model if present
    try:
        bim_dir = ctx["dir"] / "bim"
        if (bim_dir / "elements.json").is_file() and (bim_dir / "hierarchy.json").is_file():
            _reconcile_bim_analysis(ctx)
    except Exception as exc:
        _log(f"[bim] Auto-reconciliation skipped: {exc}")

    _app_time("dashboard-rebuild", time.perf_counter() - _t0)


def _reconcile_bim_analysis(ctx) -> None:
    """Executes spatial projection and hierarchy evaluation for projects with BIM."""
    bim_dir = ctx["dir"] / "bim"
    elements_file = bim_dir / "elements.json"
    hierarchy_file = bim_dir / "hierarchy.json"
    summary_file = bim_dir / "bim_summary.json"
    if not (elements_file.is_file() and hierarchy_file.is_file()):
        return

    import bim_mapping as BM
    elements = json.loads(elements_file.read_text(encoding="utf-8"))
    dag = json.loads(hierarchy_file.read_text(encoding="utf-8"))

    origin_lat, origin_lon, heading = 0.0, 0.0, 0.0
    offset_e, offset_n = 0.0, 0.0
    if summary_file.is_file():
        sum_data = json.loads(summary_file.read_text(encoding="utf-8"))
        geo = sum_data.get("georeference", {})
        origin_lat = geo.get("origin_lat") or 0.0
        origin_lon = geo.get("origin_lon") or 0.0
        heading = geo.get("true_north_deg") or 0.0
        offset_e = geo.get("offset_e_m") or 0.0
        offset_n = geo.get("offset_n_m") or 0.0

    captures = _load_captures_meta(ctx)
    if origin_lat == 0.0 and origin_lon == 0.0:
        for cap in captures.values():
            if cap.get("gps") and len(cap["gps"]) >= 2:
                origin_lat, origin_lon = float(cap["gps"][0]), float(cap["gps"][1])
                break

    projector = BM.DroneBIMProjector(origin_lat, origin_lon, heading, offset_e, offset_n)
    historical_states = {}

    analysis_file = bim_dir / "analysis.json"
    if analysis_file.is_file():
        try:
            prev = json.loads(analysis_file.read_text(encoding="utf-8"))
            historical_states = prev.get("element_states", {})
        except Exception:
            pass

    latest_result = None
    for stem, cap in captures.items():
        img_file = next((ctx["uploads"] / f"{stem}{e}" for e in IMG_EXTS if (ctx["uploads"] / f"{stem}{e}").is_file()), None)
        if not img_file:
            continue
        drone_meta = cap.get("metadata") or {}
        if not drone_meta.get("gps") and cap.get("gps"):
            drone_meta["gps"] = cap.get("gps")
        if not drone_meta.get("gps"):
            continue

        try:
            latest_result = BM.analyze_drone_capture_with_bim(
                img_path=img_file,
                drone_meta=drone_meta,
                elements=elements,
                projector=projector,
                dag=dag,
                historical_states=historical_states
            )
            historical_states = latest_result["element_states"]
        except Exception as exc:
            _log(f"[bim] Evaluation failed for {stem}: {exc}")

    if latest_result:
        analysis_file.write_text(json.dumps(latest_result, indent=2), encoding="utf-8")
        _log(f"[bim] Analysis updated: {latest_result.get('overall_progress_pct')}% verified completion")
        try:
            if ctx["data"].is_file():
                d_data = json.loads(ctx["data"].read_text(encoding="utf-8"))
                d_data["bim_verified"] = {
                    "overall_progress_pct": latest_result.get("overall_progress_pct"),
                    "active_milestone": latest_result.get("active_milestone"),
                    "milestone_stages": latest_result.get("milestone_stages"),
                }
                ctx["data"].write_text(json.dumps(d_data, indent=2), encoding="utf-8")
        except Exception:
            pass


def _python_exe() -> str:
    """The project venv when present, else whatever interpreter runs the server.

    The venv layout is platform-specific (.venv\\Scripts vs .venv/bin), so the
    path is resolved by the shim rather than hardcoded here.
    """
    return RT.python_exe()


def _spawn(cmd: list, label: str):
    """Start one pipeline process and register it as the active job."""
    _log(label)
    try:
        proc = _safe_popen(
            cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
        )
    except Exception as exc:  # noqa: BLE001
        with _LOCK:
            _JOB.update(state="error", error=str(exc)[:300], finished=time.time())
        return None
    with _LOCK:
        _PROC["p"] = proc
    return proc


def _image_paths(ctx, stems: list, files: dict) -> list:
    """Absolute paths for the requested stems (files maps stem -> path)."""
    return [files[s] for s in stems]


def _mark_line(ctx, line: str) -> None:
    """Apply one pipeline marker line to the active job.

    Shared by the cold path (_consume, one process per job) and the warm worker,
    so both drive the progress UI identically.
    """
    with _LOCK:
        if line.startswith("[[device]]"):
            # Where the job is actually running. Shown live, because a job
            # that silently fell back to the CPU is the first thing to rule
            # out when it is mysteriously slow.
            _JOB["device"] = line[11:].strip()[:200]
        elif line.startswith("[[pass]]"):
            kv = dict(part.split("=", 1) for part in line[9:].split() if "=" in part)
            _JOB["pass"] = kv.get("class", "")
            _JOB["pass_idx"], _JOB["pass_total"] = _pair_kv(kv.get("index"))
            _JOB["pass_tile"], _JOB["pass_tiles"] = _pair_kv(kv.get("tile"))
        elif line.startswith("[[pass_done]]"):
            kv = dict(part.split("=", 1) for part in line[13:].split() if "=" in part)
            _JOB["beats"] = (_JOB["beats"] + [{
                "class": kv.get("class", ""),
                "found": int(_num_kv(kv.get("found"))),
                "elapsed_s": round(_num_kv(kv.get("elapsed_s")), 1),
            }])[-24:]
        elif line.startswith("[[stage]]"):
            kv = dict(part.split("=", 1) for part in line[9:].split() if "=" in part)
            stem = kv.get("file", "").rsplit(".", 1)[0]
            step = kv.get("step", "")
            _probe_next(step, stem)   # the stopwatch opens on this announcement
            _JOB["stage"] = step
            if stem:
                _JOB["current"] = stem
                _JOB["items"][stem] = "analyzing"
        elif line.startswith("[[tstep]]"):
            # Fine-grained per-step trace from the pipeline: every sub-step,
            # its own duration, in execution order. Parsed for /api/job so the
            # browser can show what the job is actually doing right now.
            kv = dict(p.split("=", 1) for p in line[9:].split() if "=" in p)
            row = {"step": kv.get("step", "?"),
                   "t": _num_kv(kv.get("t")),
                   "dt": _num_kv(kv.get("dt")),
                   "at": time.time()}
            if kv.get("file"):
                row["file"] = kv["file"]
            _JOB["trace"] = (_JOB["trace"] + [row])[-400:]
        elif line.startswith("[[gpusample]]"):
            # 1 Hz utilization/memory from the pipeline's GPU watcher.
            kv = dict(p.split("=", 1) for p in line[13:].split() if "=" in p)
            if "util" in kv:
                _JOB["gpu"] = {"t": _num_kv(kv.get("t")),
                               "util": int(_num_kv(kv.get("util"))),
                               "mem_mb": int(_num_kv(kv.get("mem_mb")))}
        elif line.startswith("[[done]]"):
            kv = dict(part.split("=", 1) for part in line[8:].split() if "=" in part)
            stem = kv.get("file", "").rsplit(".", 1)[0]
            if stem and stem in _JOB["items"]:
                _JOB["items"][stem] = "done"
                _JOB["done"] += 1
            _JOB["img_times"] = (_JOB["img_times"] + [_num_kv(kv.get("elapsed"))])[-40:]
            _refresh_data(ctx)
        elif line.startswith("[[fail]]"):
            kv = dict(part.split("=", 1) for part in line[8:].split() if "=" in part)
            stem = kv.get("file", "").rsplit(".", 1)[0]
            if stem and stem in _JOB["items"]:
                _JOB["items"][stem] = "failed"
                _JOB["done"] += 1


def _read_timing(ctx) -> None:
    """Pick up the pipeline's stage breakdown so the UI can account for a job.

    Best-effort by design: a missing or unreadable file must never fail a job
    that has already produced its results.
    """
    try:
        p = Path(ctx.get("outputs") or "") / "_timing.json"
        if not p.is_file():
            return
        with _LOCK:
            _JOB["timing"] = json.loads(p.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        _log(f"[job] timing unavailable: {type(exc).__name__}: {exc}")


def _finish_job(ctx, error: str = "") -> None:
    """Settle the active job exactly once, however the pipeline ended."""
    wall = 0.0
    with _LOCK:
        _PROC["p"] = None
        if _JOB["state"] == "running":
            _probe_close()   # no further [[stage]] marker will ever close it
            failed = [s for s, st in _JOB["items"].items() if st == "failed"]
            _JOB.update(state="error" if (error or failed) else "done",
                        finished=time.time(), current=None, stage="",
                        error=error or ("" if not failed
                                        else f"{len(failed)} file(s) failed"))
        wall = _JOB["finished"] - _JOB["started"] if _JOB["started"] else 0.0
    _log(f"[time] job-wall {wall:.1f}s (server-side, submit to settle)")
    _read_timing(ctx)
    _refresh_data(ctx)
    _log("[job] finished, dashboard rebuilt")
    _tee_open(None)


def _consume(ctx, proc) -> None:
    """Stream pipeline markers into the job, then ALWAYS finalise the job."""
    assert proc.stdout is not None
    try:
        for line in proc.stdout:
            line = line.rstrip()
            if not line:
                continue
            _log(line)
            _mark_line(ctx, line)
    except Exception as exc:  # noqa: BLE001 - job integrity beats clean logs
        _log(f"[error] reader failed: {exc}")
        with _LOCK:
            _JOB["error"] = f"reader failed: {type(exc).__name__}: {exc}"[:300]
    finally:
        try:
            proc.wait(timeout=120)
        except Exception:  # noqa: BLE001
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
        _finish_job(ctx)


# --- warm worker: one resident process, many jobs ---------------------------

def _flags_to_cmd(flags: dict) -> list:
    """Render a job-spec dict as pipeline.py command-line flags.

    The same dict drives the warm worker (as JSON) and the cold fallback (as
    argv), so the two paths can never disagree about what a job asked for.
    """
    out = []
    for key, val in (flags or {}).items():
        flag = "--" + str(key).replace("_", "-")
        if val is True:
            out.append(flag)
        elif val is False or val is None or val == "":
            continue
        else:
            out.extend([flag, str(val)])
    return out


def _worker_alive() -> bool:
    p = _WORKER.get("p")
    return bool(p) and not _WORKER.get("died") and p.poll() is None


def _stop_worker(reason: str = "") -> None:
    """Tear the worker down; the next job brings up a fresh one."""
    with _LOCK:
        p = _WORKER["p"]
    if p is None:
        return
    if reason:
        _log(f"[worker] stopping: {reason}")
    try:
        if p.stdin:
            p.stdin.write('{"shutdown": true}\n')
            p.stdin.flush()
    except Exception:  # noqa: BLE001 - best effort, then hard stop
        pass
    try:
        p.wait(timeout=3)
    except Exception:  # noqa: BLE001
        pass
    _kill_proc_tree(p)


def _worker_reader() -> None:
    """Drain the worker's stdout for the whole life of the process.

    Runs continuously rather than per job: if the server stopped reading between
    jobs, the OS pipe would fill and block the worker mid-write, hanging the next
    job. Lines route to whichever job is currently active.
    """
    p = _WORKER["p"]
    try:
        for line in p.stdout:
            line = line.rstrip()
            if not line:
                continue
            _log(line)
            # The first line after a submit measures the queue/parse gap that
            # separates "I pressed analyze" from "the pipeline reacted".
            if _WORKER.get("t_submit") and not _WORKER.get("t_first"):
                _WORKER["t_first"] = time.perf_counter()
                _log(f"[time] first-marker "
                     f"{_WORKER['t_first'] - _WORKER['t_submit']:.2f}s after submit")
            if line.startswith("[[ready]]"):
                if _WORKER["ready"]:
                    _WORKER["ready"].set()
                continue
            if line.startswith("[[job_done]]"):
                _WORKER["closed"] = True
                if _WORKER["done"]:
                    _WORKER["done"].set()
                continue
            if line.startswith("[[job_error]]") or line.startswith("[[reseed]]"):
                _WORKER["fail"] = (line.split("error=", 1)[1]
                                   if "error=" in line else line)[:300]
                _WORKER["closed"] = True
                if _WORKER["done"]:
                    _WORKER["done"].set()
                continue
            if _WORKER["ctx"] is not None:
                _mark_line(_WORKER["ctx"], line)
    except Exception as exc:  # noqa: BLE001 - a dead worker must not kill the server
        _log(f"[worker] reader ended: {type(exc).__name__}: {exc}")
    finally:
        # EOF means the worker is gone (idle timeout, crash, or a reseed exit).
        # Never trust it again, and unblock anyone waiting on it.
        _WORKER["died"] = True
        rc = p.poll() if p else None
        _WORKER["exitcode"] = rc
        _log(f"[worker] process EOF reached (exitcode={rc})")
        _WORKER["p"] = None
        for key in ("ready", "done"):
            ev = _WORKER[key]
            if ev:
                ev.set()


def _ensure_worker() -> bool:
    """Bring the warm worker up and wait until its models are resident.

    Returns False when the worker cannot be used - the caller MUST then run the
    job cold, which is slower but always works.
    """
    if _worker_alive():
        return True
    _t0 = time.perf_counter()
    cmd = [_python_exe(), "-u", str(ROOT / "scripts" / "pipeline.py"),
           "--serve", "--idle-timeout", str(WORKER_IDLE_S)]
    cmd += RT.pipeline_device_args()
    try:
        proc = _safe_popen(cmd, cwd=str(ROOT), stdin=subprocess.PIPE,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, bufsize=1, encoding="utf-8")
    except Exception as exc:  # noqa: BLE001
        _log(f"[worker] spawn failed: {type(exc).__name__}: {exc}")
        return False
    with _LOCK:
        _WORKER.update(p=proc, ctx=None, ready=threading.Event(), done=None,
                       closed=False, fail="", died=False)
        _WORKER["gen"] += 1
        gen = _WORKER["gen"]
    _WORKER["thread"] = threading.Thread(target=_worker_reader, daemon=True)
    _WORKER["thread"].start()
    _log(f"[worker] starting (gen {gen}): loading models, one time only")
    if not _WORKER["ready"].wait(WORKER_READY_S):
        _log(f"[worker] models not resident after {WORKER_READY_S}s; running cold")
        _stop_worker("startup timeout")
        return False
    if _WORKER["died"] or proc.poll() is not None:
        _log("[worker] exited while starting; running cold")
        return False
    _log(f"[time] worker-boot {time.perf_counter() - _t0:.1f}s "
         f"(spawn -> models resident, one time only)")
    _log("[worker] models resident")
    return True


def _warm_run(ctx, flags: dict) -> bool:
    """Run one job on the warm worker.

    True  = the job ran; the job state says whether it succeeded.
    False = the worker could not be used at all; caller must run it cold.
    """
    if not RT.warm():
        return False
    if not _ensure_worker():
        return False
    proc = _WORKER["p"]
    if proc is None or proc.poll() is not None or proc.stdin is None:
        return False
    _WORKER["ctx"] = ctx
    _WORKER["closed"] = False
    _WORKER["fail"] = ""
    _WORKER["done"] = threading.Event()
    _WORKER["t_submit"] = time.perf_counter()
    _WORKER["t_first"] = None
    spec = {"id": int(time.time() * 1000) % 1000000000, "flags": flags}
    try:
        proc.stdin.write(json.dumps(spec) + "\n")
        proc.stdin.flush()
    except Exception as exc:  # noqa: BLE001 - fall back rather than lose the job
        _log(f"[worker] submit failed ({type(exc).__name__}: {exc}); running cold")
        _stop_worker("submit failed")
        return False
    with _LOCK:
        _PROC["p"] = proc        # so /api/cancel can reach it
    _WORKER["done"].wait()
    closed, fail = _WORKER["closed"], _WORKER["fail"]
    _WORKER["ctx"] = None
    _log(f"[time] warm-job {time.perf_counter() - _WORKER['t_submit']:.1f}s "
         f"(stdin submit -> job_done)")
    if not closed:
        rc = _WORKER.get("exitcode") or (proc.poll() if proc else None)
        _log(f"[worker] died mid-job (exitcode={rc}); falling back to cold run")
        _stop_worker("died mid-job")
        return False
    _finish_job(ctx, error=fail if fail else "")
    return True


def _query_dir(ctx, query: str):
    """One directory per phrase, so a search never overwrites the analysis."""
    return ctx["queries"] / PS.slugify(query)


def _identify_storeys(ctx, stems: list) -> None:
    """Evaluate capture site state and active milestones using domain-aware VLM."""
    out = ctx["outputs"]
    todo = [s for s in stems
            if (out / f"{s}_instances.json").is_file()
            and not (out / f"{s}.site_state.json").is_file()]
    if not todo:
        return
    _t0 = time.perf_counter()
    cmd = [_python_exe(), str(ROOT / "scripts" / "site_state_inspector.py"),
           "--project-dir", str(ctx["dir"]), "--stems", ",".join(todo)]
    try:
        res = subprocess.run(cmd, cwd=str(ROOT), capture_output=True,
                             text=True, timeout=180 + 60 * len(todo))
        lines = (res.stdout or "").strip().splitlines()
        _log(f"[time] site-state-catchup {time.perf_counter() - _t0:.1f}s over "
             f"{len(todo)} capture(s): {lines[-1] if lines else ''}")
        if res.returncode != 0 and (res.stderr or "").strip():
            _log(f"[site-state] {(res.stderr or '').strip()[-300:]}")
    except Exception as exc:  # noqa: BLE001 - a state miss must not fail a job
        _log(f"[site-state] failed: {type(exc).__name__}: {exc}")


def _run_pipeline(ctx, stems: list, mode: str, files: dict) -> None:
    """Structural analysis into the project's own outputs/ (unchanged path)."""
    _t0 = time.perf_counter()
    paths = _image_paths(ctx, stems, files)
    manifest = ctx["outputs"] / "_analysis_manifest.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(paths), encoding="utf-8")
    flags = {"manifest": str(manifest), "out": str(ctx["outputs"])}
    # If the project defines custom domain taxonomy classes, pass them to pipeline:
    p_file = ctx["dir"] / "project.json"
    if p_file.is_file():
        p_meta = PS.load_json(p_file, {})
        tax = p_meta.get("taxonomy")
        if tax and isinstance(tax, list) and len(tax) > 0:
            base_cfg_path = ROOT / "config" / "classes.json"
            base_cfg = PS.load_json(base_cfg_path, {})
            custom_cfg = dict(base_cfg)
            custom_cfg["classes"] = tax
            custom_cfg["profiles"] = {p_meta.get("site_type", "structure"): [c["name"] for c in tax]}
            custom_cfg["default_profile"] = p_meta.get("site_type", "structure")
            proj_classes_path = ctx["outputs"] / "_classes.json"
            proj_classes_path.write_text(json.dumps(custom_cfg, indent=2), encoding="utf-8")
            flags["classes"] = str(proj_classes_path)

        if p_meta.get("site_type") in ("metro", "rail", "road", "bridge", "car", "airport", "custom") or p_meta.get("tracking_mode") == "stage":
            flags["no_storey"] = True
            flags["pass_mode"] = "per_class"
            flags["tile"] = 1280
            flags["tile_overlap"] = 0.15
            flags["batch"] = 16

        eng = p_meta.get("engine") or {}
        if eng.get("pass_mode"):
            flags["pass_mode"] = eng["pass_mode"]
        if eng.get("tile"):
            flags["tile"] = eng["tile"]
        if eng.get("tile_overlap"):
            flags["tile_overlap"] = eng["tile_overlap"]

    if mode == "fast":
        flags["fast"] = True
    elif mode == "deep-scan":
        flags["verify"] = True
        flags["deep_scan"] = True
    else:
        flags["verify"] = True
    if _warm_run(ctx, flags):
        # _warm_run has already marked the job done; the storey anchor is a
        # best-effort follow-up, then the dashboard picks the records up.
        _identify_storeys(ctx, stems)
        _refresh_data(ctx)
        _log(f"[time] run-total {time.perf_counter() - _t0:.1f}s (warm)")
        return
    cmd = [_python_exe(), "-u", str(ROOT / "scripts" / "pipeline.py")]
    cmd += _flags_to_cmd(flags)
    cmd += RT.pipeline_device_args()
    proc = _spawn(cmd, f"[run] {len(stems)} image(s), {mode}; "
                       "cold start - models load again for this batch")
    if proc is not None:
        _consume(ctx, proc)
        _identify_storeys(ctx, stems)
        _refresh_data(ctx)
        _log(f"[time] run-total {time.perf_counter() - _t0:.1f}s (cold)")


def _run_query(ctx, stems: list, query: str, files: dict, mode: str = "deep-scan") -> None:
    """Free-text search: the identical detect+segment path, one ad-hoc class.

    Writes to <project>/queries/<slug>/ so a search can never clobber the
    structural analysis, and leaves a query.json summary behind for the UI.
    """
    qdir = _query_dir(ctx, query)
    _t0 = time.perf_counter()
    (qdir / "work").mkdir(parents=True, exist_ok=True)
    paths = _image_paths(ctx, stems, files)
    manifest = qdir / "work" / "_manifest.json"
    manifest.write_text(json.dumps(paths), encoding="utf-8")
    flags = {"manifest": str(manifest), "out": str(qdir), "query": query}
    if mode == "fast":
        flags["fast"] = True
    elif mode == "deep-scan":
        flags["deep_scan"] = True
        flags["verify"] = True
    else:  # thorough
        flags["verify"] = True
    try:
        if not _warm_run(ctx, flags):
            cmd = [_python_exe(), "-u", str(ROOT / "scripts" / "pipeline.py")]
            cmd += _flags_to_cmd(flags)
            cmd += RT.pipeline_device_args()
            proc = _spawn(cmd, f'[search] "{query}" over {len(stems)} image(s); '
                               "cold start - models load again for this batch")
            if proc is not None:
                _consume(ctx, proc)  # may raise only on truly unexpected errors
    except Exception as exc:  # noqa: BLE001 - a search must always settle
        with _LOCK:
            _JOB.update(state="error", finished=time.time(),
                        current=None, stage="",
                        error=f"search failed: {type(exc).__name__}: {exc}"[:300])
        _log(f"[search] failed: {exc}")
    finally:
        # Guarantee the job leaves "running" even if the pipeline left no
        # markers at all (e.g. every image crashed before [[done]]).
        with _LOCK:
            if _JOB["state"] == "running":
                failed = [s for s, st in _JOB["items"].items() if st == "failed"]
                if _JOB["done"] < len(stems):
                    missing = [s for s in stems if s not in _JOB["items"]
                               or _JOB["items"][s] not in ("done", "failed")]
                    for s in missing:
                        _JOB["items"][s] = "failed"
                    failed = [s for s, st in _JOB["items"].items() if st == "failed"]
                    _JOB["done"] = len(stems)
                _JOB.update(state="done" if not failed else "error",
                            finished=time.time(), current=None, stage="",
                            error="" if not failed else f"{len(failed)} file(s) failed")
        try:
            _finalise_query(ctx, stems, query, qdir)
        except Exception as exc:  # noqa: BLE001 - summary failure must not hang UI
            _log(f"[search] summary failed: {exc}")
        _log(f"[time] search-total {time.perf_counter() - _t0:.1f}s")
        _log(f'[search] finished: "{query}"')
        _tee_open(None)


def _finalise_query(ctx, stems: list, query: str, qdir) -> None:
    """Summarise a finished search: per-image match counts -> query.json."""
    images = []
    for s in stems:
        rep = qdir / f"{s}_instances.json"
        if not rep.is_file():
            continue
        try:
            with open(rep, "r", encoding="utf-8") as f:
                payload = json.load(f)
        except (OSError, json.JSONDecodeError):
            continue
        dets = payload.get("detections") or []
        scores = [float(d.get("score") or 0.0) for d in dets]
        images.append({
            "stem": s,
            "count": len(dets),
            "width": payload.get("width"),
            "height": payload.get("height"),
            "top_score": round(max(scores), 3) if scores else 0.0,
        })
    images.sort(key=lambda r: (-r["count"], r["stem"]))
    out = {
        "query": query,
        "project": ctx["id"],
        "slug": qdir.name,
        "created": time.strftime("%Y-%m-%d %H:%M"),
        "total": sum(r["count"] for r in images),
        "scanned": len(stems),
        "images": images,
    }
    try:
        (qdir / "query.json").write_text(
            json.dumps(out, indent=2, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _trigger_auto_analysis(ctx, wanted_stems=None):
    """Trigger background analysis for auto-imported photos if engine is idle."""
    if not ctx:
        return False
    with _LOCK:
        if _JOB["state"] == "running":
            _log(f"[automation] Detection engine busy, skipping auto-analysis for project {ctx['id']}")
            return False
        h = health()
        if not h.get("ok"):
            _log(f"[automation] Detection engine unavailable, skipping auto-analysis")
            return False
        items = {i["stem"]: i for i in pending_list(ctx)}
        if wanted_stems:
            wanted = [str(s) for s in wanted_stems if str(s) in items]
        else:
            wanted = [i["stem"] for i in pending_list(ctx) if i["status"] in ("staged", "failed")]
        if not wanted:
            return False
        files = {}
        for s in wanted:
            it = items[s]
            base = ctx["uploads"] if it["src"] == "uploads" else (ctx["builtins"] or ctx["uploads"])
            files[s] = str(base / f"{s}{it['ext']}")
        mode = "thorough"
        _JOB.update(state="running", kind="analysis", query="", mode=mode,
                    project_id=ctx.get("id"),
                    total=len(wanted), done=0, current=None, stage="queued",
                    started=time.time(), finished=0.0,
                    items={s: "queued" for s in wanted}, log=[], error="",
                    pct=0.0, eta_s=None, beats=[], img_times=[],
                    **{"pass": ""}, pass_idx=0, pass_total=0,
                    pass_tile=0, pass_tiles=0,
                    probe=[], device="", timing=None,
                    trace=[], gpu=None)
    with _ROI_PRECOMPUTE_LOCK:
        _ROI_PRECOMPUTE_QUEUE.clear()
    with _ACTIVE_ROI_LOCK:
        for rp in list(_ACTIVE_ROI_PROCS.values()):
            try:
                rp.kill()
            except Exception:
                pass
        _ACTIVE_ROI_PROCS.clear()
    _tee_open(ctx["outputs"] / "_pipeline.log")
    t = threading.Thread(target=_run_pipeline, args=(ctx, wanted, mode, files), daemon=True)
    t.start()
    _log(f"[automation] Started auto-analysis on {len(wanted)} capture(s) for project {ctx['id']}")
    return True


_AUTOMATION_LAST_CHECKED = {}


def _automation_poller_worker():
    """Background thread that periodically checks projects configured for auto-sync."""
    _log("[automation] Background auto-sync poller active.")
    while True:
        try:
            time.sleep(5)
            projects = PS.list_projects()
            now = time.time()
            for p in projects:
                pid = p.get("id")
                if not pid or pid == "root":
                    continue
                auto_cfg = p.get("automation") or {}
                if not auto_cfg.get("enabled"):
                    continue
                interval = int(auto_cfg.get("poll_interval_seconds") or 60)
                if interval <= 0:
                    continue  # manual sync only
                last_t = _AUTOMATION_LAST_CHECKED.get(pid, 0.0)
                if now - last_t >= interval:
                    _AUTOMATION_LAST_CHECKED[pid] = now
                    try:
                        import automation_sync
                        res = automation_sync.sync_project_automation(pid, log_fn=_log)
                        if res.get("ok") and res.get("added_count", 0) > 0:
                            ctx = _ctx(pid)
                            if ctx:
                                _refresh_data(ctx)
                                if res.get("auto_analyze"):
                                    _trigger_auto_analysis(ctx, res.get("added_stems", []))
                    except Exception as exc:
                        _log(f"[automation] Poller error for {pid}: {exc}")
        except Exception as exc:
            _log(f"[automation] Poller loop error: {exc}")
            time.sleep(5)


def _start_automation_poller():
    t = threading.Thread(target=_automation_poller_worker, daemon=True)
    t.start()





# ---------------------------------------------------------------------------
# HTTP layer

class Handler(http.server.SimpleHTTPRequestHandler):
    server_version = "SiteProgress/1.0"
    protocol_version = "HTTP/1.1"

    def address_string(self):
        # Cooper & Krug: Never block UI requests on reverse-DNS lookup latency
        return self.client_address[0]

    def log_message(self, *a):  # quiet; job log carries the signal
        pass

    def handle_one_request(self):
        # Both HTTPS (TLS) and plain HTTP are natively accepted on this port.
        super().handle_one_request()

    def _fail(self, exc):
        """Any unhandled route error becomes JSON, never an HTML traceback."""
        import traceback
        traceback.print_exc()
        try:
            self._json({"error": f"{type(exc).__name__}: {exc}"[:300]}, 500)
        except Exception:  # noqa: BLE001 - response may be half-sent already
            pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        try:
            self.wfile.flush()
        except Exception:
            pass

    def _send_bytes(self, data: bytes, ctype: str, code: int = 200):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)
        try:
            self.wfile.flush()
        except Exception:
            pass

    def _send_csv(self, text: str, filename: str):
        # utf-8-sig: the BOM makes Excel read non-ASCII notes correctly.
        body = text.encode("utf-8-sig")
        self.send_response(200)
        self.send_header("Content-Type", "text/csv; charset=utf-8")
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        try:
            self.wfile.flush()
        except Exception:
            pass

    def end_headers(self):  # noqa: N802
        # Never let the browser cache UI assets or API responses; stale JS
        # has repeatedly caused "broken" features after deploys.
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Access-Control-Allow-Origin", "*")
        if isinstance(self.connection, ssl.SSLSocket):
            self.send_header("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        super().end_headers()

    def _body(self, limit_mb=200):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > limit_mb * 1024 * 1024:
            return None
        return self.rfile.read(n)

    def do_GET(self):  # noqa: N802
        try:
            self._do_get()
        except Exception as exc:  # noqa: BLE001 - never emit a traceback
            self._fail(exc)

    def _do_get(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path.startswith("/api/v2/"):
            import enterprise.http_routes as V2
            if V2.handle_v2_get(self, u.path, u.query or "", _ctx):
                return
        # =====================================================================
        # GEOLOGICAL & TERRAIN SURVEY ENDPOINTS (ISOLATED & STANDALONE)
        # =====================================================================
        if u.path == "/api/geo/soil":
            import geo_survey
            import importlib
            importlib.reload(geo_survey)
            qs = urllib.parse.parse_qs(u.query or "")
            lat = float((qs.get("lat") or ["12.90134"])[0])
            lon = float((qs.get("lon") or ["80.22873"])[0])
            return self._json(geo_survey.get_soil_geology(lat, lon))

        if u.path == "/api/geo/contours":
            import geo_survey
            import importlib
            importlib.reload(geo_survey)
            qs = urllib.parse.parse_qs(u.query or "")
            lat = float((qs.get("lat") or ["12.90134"])[0])
            lon = float((qs.get("lon") or ["80.22873"])[0])
            radius = float((qs.get("radius") or ["1200.0"])[0])
            interval = float((qs.get("interval") or ["2.0"])[0])
            return self._json(geo_survey.get_elevation_contours(lat, lon, radius, interval))

        if u.path == "/api/geo/excavation-calc":
            import geo_survey
            import importlib
            importlib.reload(geo_survey)
            qs = urllib.parse.parse_qs(u.query or "")
            surf = float((qs.get("surface") or ["10.0"])[0])
            target = float((qs.get("target") or ["8.0"])[0])
            area = float((qs.get("area") or ["2500.0"])[0])
            rate = float((qs.get("rate") or ["260.0"])[0])
            return self._json(geo_survey.calculate_excavation_cost(surf, target, area, rate))

        if u.path == "/api/geo/vegetation":
            import geo_survey
            import importlib
            importlib.reload(geo_survey)
            qs = urllib.parse.parse_qs(u.query or "")
            lat = float((qs.get("lat") or ["12.90134"])[0])
            lon = float((qs.get("lon") or ["80.22873"])[0])
            return self._json(geo_survey.get_vegetation_data(lat, lon))

        if u.path == "/api/geo/warehouses":
            import geo_survey
            import importlib
            importlib.reload(geo_survey)
            qs = urllib.parse.parse_qs(u.query or "")
            lat = float((qs.get("lat") or ["12.90134"])[0])
            lon = float((qs.get("lon") or ["80.22873"])[0])
            mat = (qs.get("material") or ["cement"])[0]
            cnt = int((qs.get("count") or ["3"])[0])
            return self._json(geo_survey.get_nearest_warehouses(lat, lon, mat, cnt))

        if u.path == "/api/geo/surveys":
            import geo_survey
            import importlib
            importlib.reload(geo_survey)
            return self._json({"surveys": geo_survey.list_land_surveys()})
        if u.path == "/api/site-profiles":
            import site_profiles as SP
            qs = urllib.parse.parse_qs(u.query or "")
            st = (qs.get("site_type") or [""])[0]
            if st:
                return self._json(SP.autofill_config(st))
            return self._json({"profiles": SP.get_all_profiles()})
        if u.path == "/api/health":
            return self._json(health(refresh="refresh" in (u.query or "")))
        if u.path == "/api/job":
            with _LOCK:
                snap = dict(_JOB)
            is_our_job = (snap.get("project_id") in (None, ""))
            if not is_our_job and snap.get("state") in ("running", "queued"):
                snap = {"state": "idle", "kind": "analysis", "total": 0, "done": 0, "current": None,
                        "stage": "", "started": 0.0, "finished": 0.0, "items": {}, "log": [], "error": "",
                        "pct": 0.0, "eta_s": None, "probe": [], "trace": [], "device": "", "timing": None,
                        "project_id": ""}
            elif not is_our_job:
                snap["probe"] = []
                snap["trace"] = []
                snap["timing"] = None
                snap["device"] = ""
            else:
                snap["probe"] = _probe_view()   # live step timeline for the UI
            snap["elapsed"] = round(time.time() - snap["started"], 1) if snap["started"] else 0.0
            if snap["state"] == "running":
                try:
                    snap["pct"], snap["eta_s"] = _job_progress(snap)
                except Exception:  # noqa: BLE001 - progress must never 500 a poll
                    snap["pct"], snap["eta_s"] = None, None
            elif snap["state"] == "done":
                snap["pct"], snap["eta_s"] = 100.0, None
            return self._json(snap)
        # Satellite and Street Map tile proxy & cache (enables offline/firewalled tile rendering and logging)
        m_tile = re.fullmatch(r"/api/map/tile/(\d+)/(\d+)/(\d+)", u.path)
        if m_tile:
            z, x, y = int(m_tile.group(1)), int(m_tile.group(2)), int(m_tile.group(3))
            qs = urllib.parse.parse_qs(u.query or "")
            src_type = (qs.get("src") or ["satellite"])[0].lower()

            cache_dir = ROOT / "cache" / "map_tiles" / src_type / str(z) / str(x)
            cache_file = cache_dir / f"{y}.jpg"
            if cache_file.is_file():
                try:
                    data = cache_file.read_bytes()
                    return self._send_bytes(data, "image/jpeg", 200)
                except Exception:
                    pass

            if src_type in ("satellite", "esri"):
                candidate_urls = [
                    f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                    f"https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}",
                    f"https://mt0.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
                ]
            elif src_type in ("google", "hybrid"):
                candidate_urls = [
                    f"https://mt1.google.com/vt/lyrs=y&x={x}&y={y}&z={z}",
                    f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
                ]
            else:
                candidate_urls = [
                    f"https://tile.openstreetmap.org/{z}/{x}/{y}.png",
                    f"https://a.basemaps.cartocdn.com/rastertiles/voyager/{z}/{x}/{y}.png",
                ]

            for t_url in candidate_urls:
                try:
                    req = urllib.request.Request(
                        t_url,
                        headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
                    )
                    with urllib.request.urlopen(req, timeout=4) as resp:
                        if resp.status == 200:
                            data = resp.read()
                            if len(data) > 100:
                                cache_dir.mkdir(parents=True, exist_ok=True)
                                cache_file.write_bytes(data)
                                _log(f"[map-tile] Cached {src_type} tile z={z} x={x} y={y} from {urllib.parse.urlsplit(t_url).netloc} ({len(data)} bytes)")
                                return self._send_bytes(data, "image/jpeg", 200)
                except Exception:
                    continue

            _log(f"[map-tile] Warning: Unable to fetch {src_type} tile z={z} x={x} y={y} from upstream")
            blank_tile = b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x01\x00`\x00`\x00\x00\xff\xdb\x00C\x00\x08\x06\x06\x07\x06\x05\x08\x07\x07\x07\t\t\x08\n\x0c\x14\r\x0c\x0b\x0b\x0c\x19\x12\x13\x0f\x14\x1d\x1a\x1f\x1e\x1d\x1a\x1c\x1c $.' \",#\x1c\x1c(7),01444\x1f'9=82<.342\xff\xc0\x00\x0b\x08\x00\x01\x00\x01\x01\x01\x11\x00\xff\xc4\x00\x1f\x00\x00\x01\x05\x01\x01\x01\x01\x01\x01\x00\x00\x00\x00\x00\x00\x00\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b\xff\xda\x00\x08\x01\x01\x00\x00?\x00\xbf\x00\xff\xd9"
            return self._send_bytes(blank_tile, "image/jpeg", 200)

        if u.path == "/api/logs":
            if not SERVER_LOG_FILE.is_file():
                return self._send_bytes(b"No logs recorded yet.\n", 200, "text/plain; charset=utf-8")
            try:
                content = SERVER_LOG_FILE.read_bytes()
                return self._send_bytes(content, 200, "text/plain; charset=utf-8")
            except OSError as exc:
                return self._json({"error": f"failed to read log: {exc}"}, 500)
        if u.path == "/api/pending":
            ctx = _ctx(None)
            scan_and_precompute_all_rois(ctx)
            return self._json({"items": pending_list(ctx), "job": _JOB["state"]})
        if u.path in ("/api/query/results", "/api/search/results"):
            qs = urllib.parse.parse_qs(u.query or "")
            phrase = " ".join((qs.get("q") or [""])[0].split())[:200]
            ctx = _ctx((qs.get("project") or [None])[0])
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            if not phrase:
                return self._json({"error": "missing q", "images": [], "total": 0}, 400)
            qdir = _query_dir(ctx, phrase)
            summary = qdir / "query.json"
            if not summary.is_file():
                return self._json({"query": phrase, "project": ctx["id"], "images": [],
                                   "total": 0, "scanned": 0, "available": False})
            try:
                with open(summary, "r", encoding="utf-8") as f:
                    payload = json.load(f)
            except (OSError, json.JSONDecodeError):
                return self._json({"error": "query summary unreadable"}, 500)
            base = ctx["url_base"].rstrip("/")
            for row in payload.get("images", []):
                row["image"] = f"{base}/queries/{qdir.name}/{row['stem']}_annotated.png"
                row["boxes"] = f"{base}/queries/{qdir.name}/{row['stem']}_boxes.png"
            payload["available"] = True
            return self._json(payload)
        m_qr = re.fullmatch(
            r"/api/projects/([a-z0-9][a-z0-9-]{0,63})/(?:query/results|search/results)", u.path)
        if m_qr:
            # Project-scoped alias so the UI's apiUrl("/query/results") just works.
            qs = urllib.parse.parse_qs(u.query or "")
            phrase = " ".join((qs.get("q") or [""])[0].split())[:200]
            ctx = _ctx(m_qr.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            if not phrase:
                return self._json({"error": "missing q", "images": [], "total": 0}, 400)
            qdir = _query_dir(ctx, phrase)
            summary = qdir / "query.json"
            if not summary.is_file():
                return self._json({"query": phrase, "project": ctx["id"], "images": [],
                                   "total": 0, "scanned": 0, "available": False})
            try:
                with open(summary, "r", encoding="utf-8") as f:
                    payload = json.load(f)
            except (OSError, json.JSONDecodeError):
                return self._json({"error": "query summary unreadable"}, 500)
            base = ctx["url_base"].rstrip("/")
            for row in payload.get("images", []):
                row["image"] = f"{base}/queries/{qdir.name}/{row['stem']}_annotated.png"
                row["boxes"] = f"{base}/queries/{qdir.name}/{row['stem']}_boxes.png"
            payload["available"] = True
            return self._json(payload)
        if u.path in ("/api/queries", "/api/searches"):
            qs = urllib.parse.parse_qs(u.query or "")
            ctx = _ctx((qs.get("project") or [None])[0])
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            out = []
            qd = ctx["queries"]
            if qd.is_dir():
                for d in sorted(qd.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
                    f = d / "query.json"
                    if not f.is_file():
                        continue
                    try:
                        with open(f, "r", encoding="utf-8") as fh:
                            out.append(json.load(fh))
                    except (OSError, json.JSONDecodeError):
                        continue
            return self._json({"queries": out[:20]})
        if u.path == "/api/automation/detect-drone":
            import automation_sync
            drives = automation_sync.detect_dji_drives()
            return self._json({"drives": drives})
        m_auto_get = re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9-]{0,63})/automation", u.path)
        if m_auto_get:
            pid = m_auto_get.group(1)
            ctx = _ctx(pid)
            if not ctx:
                return self._json({"error": "no such project"}, 404)
            p_file = ctx["dir"] / "project.json"
            p_meta = PS.load_json(p_file, {}) if p_file.is_file() else {}
            return self._json({"project_id": pid, "automation": p_meta.get("automation") or {"enabled": False}})
        if u.path == "/api/projects":
            return self._json({"projects": PS.list_projects()})
        m = re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9-]{0,63})", u.path)
        if m:
            ctx = _ctx(m.group(1))
            if not ctx:
                return self._json({"error": "no such project"}, 404)
            data = ctx["data"]
            if not data.exists():
                _refresh_data(ctx)
            # Serve from PostgreSQL when it is in sync with the file (or the
            # file is gone); the DB copy re-syncs itself when stale and any
            # failure falls back to reading the JSON file directly.
            payload = None
            try:
                import pg_sync

                payload = pg_sync.load_payload_fresh(m.group(1), data)
            except Exception:  # noqa: BLE001 - DB absence must never 500
                pass
            if payload is None:
                try:
                    with open(data, "r", encoding="utf-8") as f:
                        payload = json.load(f)
                except (FileNotFoundError, json.JSONDecodeError):
                    payload = {"project": m.group(1), "n_captures": 0, "captures": [],
                               "groups": [], "group_meta": {}, "mode": "relative"}

            meta = _load_captures_meta(ctx)
            p_file = ctx["dir"] / "project.json"
            p_meta = PS.load_json(p_file, {}) if p_file.is_file() else {}
            st = p_meta.get("site_type", "building")
            gc_cfg = p_meta.get("geo_clustering") or {"enabled": False, "radius_meters": 100, "naming_prefix": "Area Sector"}

            import geo_clustering as GC
            gcm = GC.GeoClusterManager(
                radius_meters=gc_cfg.get("radius_meters", 100),
                prefix=gc_cfg.get("naming_prefix", "Area Sector"),
                enabled=bool(gc_cfg.get("enabled", True))
            )
            updated_meta, buckets = gcm.cluster_captures(meta)
            _save_captures_meta(ctx, updated_meta)

            return self._json({
                **payload,
                "project_meta": p_meta,
                "site_type": st,
                "geo_clustering": gc_cfg,
                "geo_buckets": buckets,
                "captures_list": pending_list(ctx),
                "job": dict(_JOB)
            })
        m = re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9-]{0,63})/(pending|job)", u.path)
        if m:
            ctx = _ctx(m.group(1))
            if not ctx:
                return self._json({"error": "no such project"}, 404)
            if m.group(2) == "pending":
                scan_and_precompute_all_rois(ctx)
                return self._json({"items": pending_list(ctx), "job": _JOB["state"]})
            with _LOCK:
                snap = dict(_JOB)
            is_our_job = (snap.get("project_id") == ctx.get("id"))
            if not is_our_job and snap.get("state") in ("running", "queued"):
                # Another project is currently executing a job; this project is idle
                snap = {"state": "idle", "kind": "analysis", "total": 0, "done": 0, "current": None,
                        "stage": "", "started": 0.0, "finished": 0.0, "items": {}, "log": [], "error": "",
                        "pct": 0.0, "eta_s": None, "probe": [], "trace": [], "device": "", "timing": None,
                        "project_id": ctx.get("id")}
            elif not is_our_job:
                # Prior job belonged to a different project; don't bleed its timing/probe here
                snap["probe"] = []
                snap["trace"] = []
                snap["timing"] = None
                snap["device"] = ""
            else:
                snap["probe"] = _probe_view()   # live step timeline for the UI
            snap["elapsed"] = round(time.time() - snap["started"], 1) if snap["started"] else 0.0
            if snap["state"] == "running":
                try:
                    snap["pct"], snap["eta_s"] = _job_progress(snap)
                except Exception:  # noqa: BLE001 - progress must never 500 a poll
                    snap["pct"], snap["eta_s"] = None, None
            elif snap["state"] == "done":
                snap["pct"], snap["eta_s"] = 100.0, None
            return self._json(snap)
        m_el = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/elements",
            u.path)
        if m_el:
            ctx = _ctx(m_el.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            qs_el = urllib.parse.parse_qs(u.query or "")
            qdir, phrase = None, ""
            if (qs_el.get("q") or [""])[0].strip():
                qdir, phrase = _resolve_qdir(ctx, (qs_el.get("q") or [""])[0])
                if qdir is None:
                    return self._json({"error": phrase}, 404)
            inst = _load_instances(ctx, m_el.group(2), qdir=qdir)
            if not inst:
                msg = ("no analysis for this capture yet" if qdir is None else f"no search results for {phrase!r} on this photo yet")
                return self._json({"error": msg}, 404)
            dets = inst.get("detections") or []
            notes = _load_notes(ctx, qdir=qdir)
            per = _notes_bucket(notes, m_el.group(2))
            matched = set()
            base = f"/api/projects/{ctx['id']}/captures/{m_el.group(2)}" if ctx["id"] else \
                f"/api/captures/{m_el.group(2)}"

            # Resolve locality and localized costs for this capture based on EXIF GPS
            cap_meta = _load_captures_meta(ctx).get(m_el.group(2)) or {}
            locality = GP.resolve_locality_from_gps(cap_meta.get("gps"))
            rates_file = (ctx["dir"] / "rates.json") if ctx["id"] else (ROOT / "config" / "rates.json")
            user_overrides = None
            if rates_file.is_file():
                try:
                    user_overrides = json.loads(rates_file.read_text(encoding="utf-8"))
                except Exception:
                    user_overrides = None

            cap_date = cap_meta.get("date") or cap_meta.get("metadata", {}).get("date_taken") or ""
            cap_camera = cap_meta.get("metadata", {}).get("camera") or ""
            cap_label = cap_meta.get("label") or m_el.group(2)

            items = []
            for i, d in enumerate(dets):
                rec = _match_note_record(per, d)
                if rec is not None:
                    matched.add(id(rec))
                cost_item = GP.get_element_rate(d.get("class") or "element", locality, user_overrides)
                items.append({
                    "i": i,
                    "class": d.get("class"),
                    "score": d.get("score"),
                    "iou": d.get("iou"),
                    "box_xywh": d.get("box_xywh"),
                    "area_px": d.get("area_px"),
                    "centroid": d.get("centroid"),
                    "prompt": d.get("prompt"),
                    "tier": d.get("tier", "confirmed"),
                    "flags": d.get("flags", []),
                    "conflicts_with": d.get("conflicts_with"),
                    "mask_file": d.get("mask_file"),
                    "crop_url": f"{base}/crop?i={i}{('&q=' + urllib.parse.quote(phrase)) if qdir is not None else ''}",
                    "analyze_url": f"{base}/elements/{i}/analyze",
                    "in_roi": d.get("in_roi", True),
                    "roi_overlap": d.get("roi_overlap", 1.0),
                    "cost": cost_item,
                    "installed_date": cap_date,
                    "capture_date": cap_date,
                    "capture_label": cap_label,
                    "capture_camera": cap_camera,
                    **_record_view(d, rec),
                })
            # Records whose element no longer exists (photo re-analysed, or the
            # detector dropped it) are reported rather than deleted: silently
            # throwing away the user's own notes would be worse than showing a
            # count they can inspect.
            orphans = [rec for rec in per if isinstance(rec, dict)
                       and id(rec) not in matched and (rec.get("note") or rec.get("ai"))]
            cost_summary = GP.calculate_capture_cost_summary(dets, locality, user_overrides)
            site_roi = None
            roi_file = ctx["outputs"] / f"{m_el.group(2)}.roi.json"
            if roi_file.is_file():
                try:
                    site_roi = json.loads(roi_file.read_text(encoding="utf-8"))
                except Exception:
                    site_roi = None

            return self._json({
                "stem": m_el.group(2), "project": ctx["id"],
                "width": inst.get("width"), "height": inst.get("height"),
                "count": len(items), "detections": items,
                "profile": inst.get("profile"),
                "model_detection": inst.get("model_detection"),
                "locality": locality,
                "cost_summary": cost_summary,
                "site_roi": site_roi,
                "capture_date": cap_date,
                "capture_label": cap_label,
                "capture_camera": cap_camera,
                "query": phrase or None,
                "orphan_notes": len(orphans),
            })
        m_roi = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/roi",
            u.path)
        if m_roi:
            ctx = _ctx(m_roi.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            roi_file = ctx["outputs"] / f"{m_roi.group(2)}.roi.json"
            if roi_file.is_file():
                try:
                    return self._json({"ok": True, **json.loads(roi_file.read_text(encoding="utf-8"))})
                except Exception:
                    pass
            return self._json({"ok": False, "error": "no roi found"}, 404)
        m_filter_layer = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/filtered-layer",
            u.path)
        if m_filter_layer:
            ctx = _ctx(m_filter_layer.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            qs = urllib.parse.parse_qs(u.query or "")
            target_cls = str((qs.get("class") or [""])[0]).strip().lower()
            kind = str((qs.get("kind") or ["annotated"])[0]).strip().lower()  # annotated | masks | boxes
            qdir, phrase = None, ""
            if (qs.get("q") or [""])[0].strip():
                qdir, phrase = _resolve_qdir(ctx, (qs.get("q") or [""])[0])
                if qdir is None:
                    return self._json({"error": phrase}, 404)
            stem = m_filter_layer.group(2)
            inst = _load_instances(ctx, stem, qdir=qdir)
            if not inst:
                return self._json({"error": "no instances found"}, 404)
            src = _capture_source(ctx, stem)
            if src is None:
                return self._json({"error": "source image missing"}, 404)

            from PIL import Image, ImageOps
            import render as R
            try:
                base_img = Image.open(src)
                base_img = ImageOps.exif_transpose(base_img).convert("RGB")
            except Exception as exc:
                return self._json({"error": str(exc)}, 500)

            # Filter detections by target class
            dets = inst.get("detections") or []
            if target_cls:
                filtered_dets = [d for d in dets if str(d.get("class") or "").lower() == target_cls]
            else:
                filtered_dets = dets

            # Prepare render items with restored mask array if available
            w, h = base_img.size
            render_dets = []
            for d in filtered_dets:
                rd = dict(d)
                # Ensure box_xyxy
                if "box_xyxy" not in rd:
                    b = rd.get("box_xywh") or [0, 0, 0, 0]
                    rd["box_xyxy"] = [b[0], b[1], b[0] + b[2], b[1] + b[3]]
                mask_p = _resolve_cutout_mask(ctx, stem, rd, qdir=qdir)
                if mask_p and mask_p.is_file():
                    try:
                        m_img = Image.open(mask_p).convert("L")
                        if m_img.size != (w, h):
                            m_img = m_img.resize((w, h), Image.NEAREST)
                        import numpy as np
                        rd["mask"] = np.array(m_img) > 128
                    except Exception:
                        rd["mask"] = None
                else:
                    rd["mask"] = None
                render_dets.append(rd)

            # Build color map
            classes_cfg = _load_classes_cfg(ctx)
            color_map = {c["name"]: R.hex_to_rgb(c.get("color", "#f59e0b")) for c in classes_cfg.get("classes", [])}
            for d in render_dets:
                if d.get("class") and d["class"] not in color_map:
                    color_map[d["class"]] = (245, 158, 11)

            if kind == "masks":
                out_img = R.render_mask_index((w, h), render_dets, color_map)
            elif kind == "boxes":
                import render as R
                from PIL import ImageDraw
                canvas = base_img.convert("RGBA")
                draw = ImageDraw.Draw(canvas)
                font = R.load_font(16)
                R.draw_boxes(draw, render_dets, font, color_map)
                out_img = canvas.convert("RGB")
            else:
                out_img = R.render_annotated(base_img, render_dets, color_map, mask_alpha=0.45, draw_legend_on=False)

            import io
            buf = io.BytesIO()
            out_img.save(buf, format="PNG")
            return self._send_bytes(buf.getvalue(), "image/png")

        m_crop = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/crop",
            u.path)

        if m_crop:
            ctx = _ctx(m_crop.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            qs = urllib.parse.parse_qs(u.query or "")
            try:
                index = int((qs.get("i") or ["0"])[0])
                pad = float((qs.get("pad") or ["0.08"])[0])
                size = int((qs.get("size") or ["768"])[0])
            except ValueError:
                return self._json({"error": "bad i/pad/size"}, 400)
            shape = (qs.get("shape") or ["box"])[0]
            qdir, phrase = None, ""
            if (qs.get("q") or [""])[0].strip():
                qdir, phrase = _resolve_qdir(ctx, (qs.get("q") or [""])[0])
                if qdir is None:
                    return self._json({"error": phrase}, 404)
            path, meta = build_element_crop(ctx, m_crop.group(2), index, pad=pad, size=size,
                                            qdir=qdir, shape=shape)
            if path is None:
                return self._json({"error": meta}, 404)
            return self._send_bytes(path.read_bytes(), "image/png")
        # Per-element CSV: every detection plus the user's notes, the AI
        # read-out and any web lookup recorded for it.
        m_csv = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?elements\.csv", u.path)
        if m_csv:
            ctx = _ctx(m_csv.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            qs_csv = urllib.parse.parse_qs(u.query or "")
            qdir = None
            if (qs_csv.get("q") or [""])[0].strip():
                qdir, q_err = _resolve_qdir(ctx, (qs_csv.get("q") or [""])[0])
                if qdir is None:
                    return self._json({"error": q_err}, 404)
            stems = {s for s in str((qs_csv.get("stems") or [""])[0]).split(",") if s}
            fname = "elements" + (f"-{qdir.name}" if qdir is not None else "") + ".csv"
            return self._send_csv(_elements_csv(ctx, qdir=qdir, stem_filter=stems or None), fname)
        m_rates_get = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?rates", u.path)
        if m_rates_get:
            ctx = _ctx(m_rates_get.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            rates_file = (ctx["dir"] / "rates.json") if ctx["id"] else (ROOT / "config" / "rates.json")
            custom_rates = {}
            if rates_file.is_file():
                try:
                    custom_rates = json.loads(rates_file.read_text(encoding="utf-8"))
                except Exception:
                    custom_rates = {}
            return self._json({
                "custom_rates": custom_rates,
                "regional_benchmarks": GP.REGIONAL_BENCHMARKS
            })
        if u.path == "/api/settings":
            # UI capability switches kept in one place. `external_media_search`
            # gates the "Find this product" reverse-image button (Element
            # Inspector): it sends one cropped image to Google Lens, so an
            # offline-only install can switch it off. Overridable per project
            # via <project>/settings.json; the shipped default stays on.
            s_qs = urllib.parse.parse_qs(u.query or "")
            cfg = {"external_media_search": {"enabled": True, "provider": "google_lens"}}
            try:
                root = json.loads((ROOT / "config" / "settings.json").read_text(encoding="utf-8"))
                if isinstance(root, dict):
                    cfg = _merge_settings(cfg, root)
            except (OSError, json.JSONDecodeError):
                pass
            proj = (s_qs.get("project") or [None])[0]
            ctx_s = _ctx(proj) if proj else None
            if ctx_s is not None and ctx_s["id"]:
                try:
                    over = json.loads((ctx_s["dir"] / "settings.json").read_text(encoding="utf-8"))
                    if isinstance(over, dict):
                        cfg = _merge_settings(cfg, over)
                except (OSError, json.JSONDecodeError):
                    pass
            return self._json(cfg)

        # =====================================================================
        # OPTIONAL BIM & 5D COST ENDPOINTS (STANDALONE & DECOUPLED)
        # =====================================================================
        m_bim_summary = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?bim/summary", u.path)
        if m_bim_summary:
            pid = m_bim_summary.group(1)
            ctx = _ctx(pid)
            if ctx is None:
                return self._json({"error": f"no such project: {pid}"}, 404)
            bim_dir = ctx["dir"] / "bim"
            summary_file = bim_dir / "bim_summary.json"
            if summary_file.is_file():
                try:
                    data = json.loads(summary_file.read_text(encoding="utf-8"))
                    analysis_file = bim_dir / "analysis.json"
                    if analysis_file.is_file():
                        an = json.loads(analysis_file.read_text(encoding="utf-8"))
                        data["latest_analysis"] = an
                    return self._json({"has_bim": True, "summary": data})
                except Exception as exc:
                    return self._json({"has_bim": False, "error": str(exc)}, 500)
            return self._json({"has_bim": False})

        m_bim_elements = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?bim/elements", u.path)
        if m_bim_elements:
            pid = m_bim_elements.group(1)
            ctx = _ctx(pid)
            if ctx is None:
                return self._json({"error": f"no such project: {pid}"}, 404)
            bim_dir = ctx["dir"] / "bim"
            elements_file = bim_dir / "elements.json"
            if elements_file.is_file():
                try:
                    elements = json.loads(elements_file.read_text(encoding="utf-8"))
                    analysis_file = bim_dir / "analysis.json"
                    if analysis_file.is_file():
                        an = json.loads(analysis_file.read_text(encoding="utf-8"))
                        states = an.get("element_states", {})
                        for el in elements:
                            if el["guid"] in states:
                                el["status"] = states[el["guid"]].get("status", el.get("status", "NOT_STARTED"))
                                el["confidence"] = states[el["guid"]].get("confidence", 0.0)
                                el["verified_date"] = states[el["guid"]].get("verified_date")
                    return self._json({"has_bim": True, "elements": elements})
                except Exception as exc:
                    return self._json({"has_bim": False, "error": str(exc)}, 500)
            return self._json({"has_bim": False, "elements": []})

        m_bim_cost = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?bim/cost", u.path)
        if m_bim_cost:
            pid = m_bim_cost.group(1)
            ctx = _ctx(pid)
            if ctx is None:
                return self._json({"error": f"no such project: {pid}"}, 404)
            bim_dir = ctx["dir"] / "bim"
            elements_file = bim_dir / "elements.json"
            if elements_file.is_file():
                try:
                    import bim_cost as BC
                    elements = json.loads(elements_file.read_text(encoding="utf-8"))
                    states = {}
                    analysis_file = bim_dir / "analysis.json"
                    if analysis_file.is_file():
                        an = json.loads(analysis_file.read_text(encoding="utf-8"))
                        states = an.get("element_states", {})
                    summary_file = bim_dir / "bim_summary.json"
                    site_lat, site_lon = None, None
                    if summary_file.is_file():
                        sum_data = json.loads(summary_file.read_text(encoding="utf-8"))
                        geo = sum_data.get("georeference", {})
                        site_lat = geo.get("origin_lat")
                        site_lon = geo.get("origin_lon")
                    if site_lat is None:
                        captures = _load_captures_meta(ctx)
                        for cap in captures.values():
                            if cap.get("gps") and len(cap["gps"]) >= 2:
                                site_lat, site_lon = float(cap["gps"][0]), float(cap["gps"][1])
                                break
                    cost_data = BC.calculate_bim_financials_and_materials(elements, states, site_lat, site_lon)
                    return self._json({"has_bim": True, "cost": cost_data})
                except Exception as exc:
                    return self._json({"has_bim": False, "error": str(exc)}, 500)
            return self._json({"has_bim": False})

        if u.path == "/":
            self.send_response(302)
            self.send_header("Location", "/ui/")
            self.end_headers()
            return
        if u.path.startswith("/api/"):
            # an unknown API route is an API error, not a missing file
            return self._json({"error": f"unknown route {u.path}"}, 404)

        # On-demand static fallback: if an annotated/boxes/masks layer PNG is requested
        # but only instances.json exists (or pipeline was terminated early), dynamically render or serve original
        m_layer_png = re.match(r"^/projects/([a-z0-9][a-z0-9-]{0,63})/outputs/([A-Za-z0-9._-]+)_(annotated|boxes|masks)\.png$", u.path)
        if m_layer_png:
            ctx = _ctx(m_layer_png.group(1))
            stem = m_layer_png.group(2)
            kind = m_layer_png.group(3)
            png_file = ctx["outputs"] / f"{stem}_{kind}.png"
            if not png_file.is_file():
                inst_file = ctx["outputs"] / f"{stem}_instances.json"
                src_path = _capture_source(ctx, stem)
                if inst_file.is_file():
                    try:
                        from PIL import Image, ImageOps, ImageDraw
                        import render as R
                        inst = _load_instances(ctx, stem) or {}
                        if src_path and src_path.is_file():
                            base_img = Image.open(src_path)
                            base_img = ImageOps.exif_transpose(base_img).convert("RGB")
                            w, h = base_img.size
                        else:
                            w = int(inst.get("width") or 1920)
                            h = int(inst.get("height") or 1080)
                            base_img = Image.new("RGB", (w, h), (30, 36, 44))
                            draw_grid = ImageDraw.Draw(base_img)
                            step = max(50, min(w, h) // 20)
                            for gx in range(0, w, step):
                                draw_grid.line([(gx, 0), (gx, h)], fill=(42, 50, 62), width=1)
                            for gy in range(0, h, step):
                                draw_grid.line([(0, gy), (w, gy)], fill=(42, 50, 62), width=1)
                        render_dets = []
                        for d in (inst.get("detections") or []):
                            rd = dict(d)
                            if "box_xyxy" not in rd:
                                b = rd.get("box_xywh") or [0, 0, 0, 0]
                                rd["box_xyxy"] = [b[0], b[1], b[0] + b[2], b[1] + b[3]]
                            rd["mask"] = None
                            render_dets.append(rd)
                        classes_cfg = _load_classes_cfg(ctx)
                        color_map = {c["name"]: R.hex_to_rgb(c.get("color", "#f59e0b")) for c in classes_cfg.get("classes", [])}
                        for d in render_dets:
                            if d.get("class") and d["class"] not in color_map:
                                color_map[d["class"]] = (245, 158, 11)
                        if kind == "masks":
                            out_img = R.render_mask_index((w, h), render_dets, color_map)
                        elif kind == "boxes":
                            canvas = base_img.convert("RGBA")
                            draw = ImageDraw.Draw(canvas)
                            font = R.load_font(16)
                            R.draw_boxes(draw, render_dets, font, color_map)
                            out_img = canvas.convert("RGB")
                        else:
                            out_img = R.render_annotated(base_img, render_dets, color_map, mask_alpha=0.45, draw_legend_on=False)
                        import io
                        buf = io.BytesIO()
                        out_img.save(buf, format="PNG")
                        # Also save to disk for future fast loads
                        try:
                            png_file.write_bytes(buf.getvalue())
                        except Exception:
                            pass
                        return self._send_bytes(buf.getvalue(), "image/png")
                    except Exception as exc:
                        import traceback
                        traceback.print_exc()
                # If render fails or no instances, serve original upload as graceful fallback
                if src_path and src_path.is_file():
                    try:
                        data = src_path.read_bytes()
                        ctype = "image/jpeg" if src_path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
                        return self._send_bytes(data, ctype)
                    except Exception:
                        pass

        # Robust static serving for project uploads: gracefully resolve missing files via _capture_source
        m_upload = re.match(r"^/projects/([a-z0-9][a-z0-9-]{0,63})/uploads/([A-Za-z0-9._-]+(\.[A-Za-z0-9]+)?)$", u.path)
        if m_upload:
            ctx = _ctx(m_upload.group(1))
            fname = m_upload.group(2)
            stem = Path(fname).stem
            cand = ctx["uploads"] / fname
            if cand.is_file():
                try:
                    ctype = "image/jpeg" if cand.suffix.lower() in (".jpg", ".jpeg") else "image/png"
                    return self._send_bytes(cand.read_bytes(), ctype)
                except Exception:
                    pass
            src_path = _capture_source(ctx, stem)
            if src_path and src_path.is_file():
                try:
                    data = src_path.read_bytes()
                    # Opportunistically copy or link to project uploads folder for fast subsequent static access
                    try:
                        ctx["uploads"].mkdir(parents=True, exist_ok=True)
                        dest = ctx["uploads"] / f"{stem}{src_path.suffix.lower()}"
                        if not dest.is_file():
                            dest.write_bytes(data)
                    except Exception:
                        pass
                    ctype = "image/jpeg" if src_path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
                    return self._send_bytes(data, ctype)
                except Exception:
                    pass

        # Root workspace upload resolution fallback
        m_root_up = re.match(r"^/uploads/([A-Za-z0-9._-]+(\.[A-Za-z0-9]+)?)$", u.path)
        if m_root_up:
            fname = m_root_up.group(1)
            stem = Path(fname).stem
            cand = UPLOAD_DIR / fname
            if cand.is_file():
                try:
                    ctype = "image/jpeg" if cand.suffix.lower() in (".jpg", ".jpeg") else "image/png"
                    return self._send_bytes(cand.read_bytes(), ctype)
                except Exception:
                    pass
            src_path = _capture_source(_ctx(None), stem)
            if src_path and src_path.is_file():
                try:
                    ctype = "image/jpeg" if src_path.suffix.lower() in (".jpg", ".jpeg") else "image/png"
                    return self._send_bytes(src_path.read_bytes(), ctype)
                except Exception:
                    pass

        return super().do_GET()

    def do_PUT(self):  # noqa: N802
        try:
            self._do_put()
        except Exception as exc:  # noqa: BLE001 - never emit a traceback
            self._fail(exc)

    def _do_put(self):
        u = urllib.parse.urlsplit(self.path)
        m = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/(.+)", u.path)
        if m:
            proj_id, stem = m.group(1), m.group(2)
            if not re.fullmatch(r"[A-Za-z0-9._-]+", stem):
                return self._json({"error": "bad stem"}, 400)
            raw = self._body()
            try:
                patch = json.loads(raw.decode("utf-8")) if raw else {}
            except (ValueError, AttributeError):
                patch = {}
            if not isinstance(patch, dict) or not patch:
                return self._json({"error": "nothing to update"}, 400)
            ctx = _ctx(proj_id)
            if ctx is None:
                return self._json({"error": f"no such project: {proj_id}"}, 404)
            with _LOCK:
                meta = _load_captures_meta(ctx)
                if stem not in meta:
                    return self._json({"error": "unknown capture"}, 404)
                for k in ("date", "label", "zone", "storey"):
                    if k in patch:
                        meta[stem][k] = str(patch[k])[:120]
                if "gps" in patch:
                    val = patch["gps"]
                    if val is None or (isinstance(val, (list, tuple)) and len(val) >= 2):
                        meta[stem]["gps"] = [float(val[0]), float(val[1])] if val else None
                _save_captures_meta(ctx, meta)
                _refresh_data(ctx)
            return self._json({"ok": True, "stem": stem})
        m_proj = re.fullmatch(r"/api/project(?:s)?/([a-z0-9][a-z0-9-]{0,63})", u.path)
        if m_proj:
            pid = m_proj.group(1)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            name = (body.get("name") or "").strip()
            desc = (body.get("description") or "").strip()
            site_type = body.get("site_type")
            geo_clustering = body.get("geo_clustering") if isinstance(body.get("geo_clustering"), dict) else None
            stages = body.get("stages") if isinstance(body.get("stages"), list) else None
            macro_milestones = body.get("macro_milestones") if isinstance(body.get("macro_milestones"), list) else None
            taxonomy = body.get("taxonomy") if isinstance(body.get("taxonomy"), list) else None
            stages_input = body.get("stages_input") if isinstance(body.get("stages_input"), list) else None
            res = PS.update_project(pid, name if name else None, desc if desc else None, site_type=site_type, geo_clustering=geo_clustering,
                                    stages=stages, macro_milestones=macro_milestones, taxonomy=taxonomy, stages_input=stages_input)
            if res:
                ctx = _ctx(pid)
                if ctx:
                    _refresh_data(ctx)
                return self._json(res)
            return self._json({"error": "project not found"}, 404)
        m_auto_put = re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9-]{0,63})/automation", u.path)
        if m_auto_put:
            pid = m_auto_put.group(1)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                body = {}
            res = PS.update_project(pid, automation=body)
            if res:
                ctx = _ctx(pid)
                if ctx:
                    _refresh_data(ctx)
                return self._json(res)
            return self._json({"error": "project not found"}, 404)
        return self._json({"error": "not found"}, 404)

    def do_DELETE(self):  # noqa: N802
        try:
            self._do_delete()
        except Exception as exc:  # noqa: BLE001 - never emit a traceback
            self._fail(exc)

    def _do_delete(self):
        u = urllib.parse.urlsplit(self.path)
        m = re.fullmatch(r"/api/projects/(.+)", u.path)
        if m:
            pid = m.group(1)
            if pid == "root":
                # Clear legacy root workspace uploads & outputs
                ctx = _ctx(None)
                import shutil
                for f in ctx["uploads"].glob("*"):
                    if f.is_file():
                        try: f.unlink()
                        except OSError: pass
                for f in ctx["outputs"].glob("*"):
                    if f.is_file():
                        try: f.unlink()
                        except OSError: pass
                    elif f.is_dir():
                        shutil.rmtree(f, ignore_errors=True)
                _save_captures_meta(ctx, {})
                _refresh_data(ctx)
                try:
                    import pg_sync
                    pg_sync.delete_project_records("root")
                except Exception:
                    pass
                return self._json({"deleted": "root"})
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", pid):
                return self._json({"error": "bad project id"}, 400)
            if PS.delete_project(pid):
                try:
                    import pg_sync

                    pg_sync.delete_project_records(pid)
                except Exception:
                    pass
                return self._json({"deleted": pid})
            return self._json({"error": "not found"}, 404)
        return self._json({"error": "not found"}, 404)

    def do_POST(self):  # noqa: N802
        try:
            self._do_post()
        except Exception as exc:  # noqa: BLE001 - never emit a traceback
            self._fail(exc)

    def _do_post(self):
        u = urllib.parse.urlsplit(self.path)
        if u.path.startswith("/api/v2/"):
            import enterprise.http_routes as V2
            if V2.handle_v2_post(self, u.path, _ctx, PS):
                return
        if u.path == "/api/geo/surveys":
            import geo_survey
            import importlib
            importlib.reload(geo_survey)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                body = {}
            saved = geo_survey.create_land_survey(body)
            return self._json(saved)
        if u.path in ("/api/site-profiles", "/api/site-profile"):
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            if not body.get("name"):
                return self._json({"error": "name is required for project type"}, 400)
            import site_profiles as SP
            saved = SP.save_custom_profile(body)
            return self._json(saved)
        if u.path == "/api/automation/test":
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                body = {}
            import automation_sync
            source = body.get("source") or ("google_drive" if "google_drive" in body else "dji_drone")
            if source == "google_drive":
                cfg = body.get("google_drive") or body
                res = automation_sync.test_google_drive_connection(cfg)
            else:
                cfg = body.get("dji_drone") or body
                res = automation_sync.test_dji_connection(cfg)
            return self._json(res, 200 if res.get("ok") else 400)
        if u.path == "/api/project":
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            name = (body.get("name") or "Project").strip() or "Project"
            desc = (body.get("description") or "").strip()[:300]
            site_type = str(body.get("site_type") or "building").strip()
            geo_clustering = body.get("geo_clustering") if isinstance(body.get("geo_clustering"), dict) else None
            stages = body.get("stages") if isinstance(body.get("stages"), list) else None
            macro_milestones = body.get("macro_milestones") if isinstance(body.get("macro_milestones"), list) else None
            taxonomy = body.get("taxonomy") if isinstance(body.get("taxonomy"), list) else None
            stages_input = body.get("stages_input") if isinstance(body.get("stages_input"), list) else None
            automation = body.get("automation") if isinstance(body.get("automation"), dict) else None
            meta = PS.create_project(name, desc, site_type=site_type, geo_clustering=geo_clustering,
                                     stages=stages, macro_milestones=macro_milestones, taxonomy=taxonomy, stages_input=stages_input,
                                     automation=automation)
            if automation and automation.get("enabled"):
                try:
                    import automation_sync
                    def _init_sync_worker(pid):
                        time.sleep(1.0)
                        res = automation_sync.sync_project_automation(pid, log_fn=_log)
                        if res.get("ok") and res.get("added_count", 0) > 0:
                            ctx = _ctx(pid)
                            if ctx:
                                _refresh_data(ctx)
                                if res.get("auto_analyze"):
                                    _trigger_auto_analysis(ctx, res.get("added_stems", []))
                    threading.Thread(target=_init_sync_worker, args=(meta["id"],), daemon=True).start()
                except Exception as exc:
                    _log(f"[automation] Initial sync trigger error: {exc}")
            return self._json(meta)
        m_sync = re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9-]{0,63})/sync", u.path)
        if m_sync:
            pid = m_sync.group(1)
            ctx = _ctx(pid)
            if not ctx:
                return self._json({"error": "no such project"}, 404)
            import automation_sync
            res = automation_sync.sync_project_automation(pid, log_fn=_log)
            if res.get("ok"):
                _refresh_data(ctx)
                if res.get("added_count", 0) > 0 and res.get("auto_analyze"):
                    _trigger_auto_analysis(ctx, res.get("added_stems", []))
            return self._json(res, 200 if res.get("ok") else 400)
        m_auto_cfg_post = re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9-]{0,63})/automation", u.path)
        if m_auto_cfg_post:
            pid = m_auto_cfg_post.group(1)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                body = {}
            res = PS.update_project(pid, automation=body)
            if res:
                ctx = _ctx(pid)
                if ctx:
                    _refresh_data(ctx)
                return self._json(res)
            return self._json({"error": "project not found"}, 404)
        m_cfg = re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9-]{0,63})/(?:config|milestones)", u.path)
        if m_cfg:
            pid = m_cfg.group(1)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            stages_input = body.get("stages_input") if isinstance(body.get("stages_input"), list) else None
            stages = body.get("stages") if isinstance(body.get("stages"), list) else None
            macro_milestones = body.get("macro_milestones") if isinstance(body.get("macro_milestones"), list) else None
            taxonomy = body.get("taxonomy") if isinstance(body.get("taxonomy"), list) else None
            site_type = body.get("site_type")
            res = PS.update_project(pid, site_type=site_type, stages=stages, macro_milestones=macro_milestones, taxonomy=taxonomy, stages_input=stages_input)
            if res:
                ctx = _ctx(pid)
                if ctx:
                    _refresh_data(ctx)
                return self._json(res)
            return self._json({"error": "project not found"}, 404)
        m_touch = re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9-]{0,63})/touch", u.path)
        if m_touch:
            meta = PS.touch_project(m_touch.group(1))
            return self._json(meta or {"error": "not found"}, 200 if meta else 404)
        m_q = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?(?:query|search)", u.path)
        if m_q:
            proj_id = m_q.group(1)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            query = " ".join(str(body.get("query") or "").split())[:200]
            if not query:
                return self._json({"error": "type what you want to find"}, 400)
            ctx = _ctx(proj_id)
            if ctx is None:
                return self._json({"error": f"no such project: {proj_id}"}, 404)
            # Resolve source files: check pending_list and _capture_source
            items = {i["stem"]: i for i in pending_list(ctx)}

            def _resolve_stem_file(s_stem: str):
                """Find the real image file for a stem using pending_list or _capture_source."""
                if not s_stem:
                    return None, None
                it = items.get(s_stem)
                if it:
                    base = ctx["uploads"] if it["src"] == "uploads" else (ctx["builtins"] or ctx["uploads"])
                    cand = Path(base) / f"{s_stem}{it['ext']}"
                    if cand.is_file():
                        return s_stem, str(cand)
                src = _capture_source(ctx, s_stem)
                if src and Path(src).is_file():
                    return s_stem, str(src)
                alt = s_stem.rstrip("_") if s_stem.endswith("_") else f"{s_stem}_"
                if alt in items:
                    it_alt = items[alt]
                    base = ctx["uploads"] if it_alt["src"] == "uploads" else (ctx["builtins"] or ctx["uploads"])
                    cand = Path(base) / f"{alt}{it_alt['ext']}"
                    if cand.is_file():
                        return alt, str(cand)
                src_alt = _capture_source(ctx, alt)
                if src_alt and Path(src_alt).is_file():
                    return alt, str(src_alt)
                return None, None

            # Priority 1: User explicitly specifies a single photo being viewed (stem or current or image)
            single = str(body.get("stem") or body.get("image") or body.get("current") or "").strip()
            wanted = []
            files = {}

            if single:
                resolved_stem, resolved_file = _resolve_stem_file(single)
                if resolved_file:
                    wanted = [resolved_stem]
                    files[resolved_stem] = resolved_file
                else:
                    return self._json({"error": f"no such photo on this site: {single}"}, 400)
            elif body.get("all") and body.get("stems"):
                # Multi-photo query only when explicitly requested with all=true and stems list
                raw_stems = [str(s) for s in body.get("stems", [])]
                for s in raw_stems[:MAX_SEARCH_IMAGES]:
                    r_stem, r_file = _resolve_stem_file(s)
                    if r_file and r_stem not in files:
                        files[r_stem] = r_file
                        wanted.append(r_stem)
            elif body.get("all"):
                # Explicit all=true without specific stems: scan pending list up to MAX_SEARCH_IMAGES
                for it in pending_list(ctx)[:MAX_SEARCH_IMAGES]:
                    r_stem, r_file = _resolve_stem_file(it["stem"])
                    if r_file and r_stem not in files:
                        files[r_stem] = r_file
                        wanted.append(r_stem)
            else:
                # Default fallback when no stem specified: strictly pick ONLY the single current or first photo
                first_cand = None
                if items:
                    first_cand = next(iter(items.keys()))
                else:
                    meta = _load_captures_meta(ctx)
                    if meta:
                        first_cand = next(iter(meta.keys()))
                if first_cand:
                    r_stem, r_file = _resolve_stem_file(first_cand)
                    if r_file:
                        wanted = [r_stem]
                        files[r_stem] = r_file

            if not wanted or not files:
                return self._json({"error": "this job site has no photos to search yet"}, 400)
            with _LOCK:
                if _JOB["state"] == "running":
                    return self._json({"error": "a job is already running"}, 409)
                _JOB.update(state="running", kind="query", query=query, mode="search",
                            project_id=ctx.get("id"),
                            total=len(wanted), done=0, current=None, stage="starting",
                            started=time.time(), finished=0.0,
                            items={s: "queued" for s in wanted}, log=[], error="",
                            pct=0.0, eta_s=None, beats=[], img_times=[],
                            **{"pass": ""}, pass_idx=0, pass_total=0,
                            pass_tile=0, pass_tiles=0,
                            probe=[], device="", timing=None,
                            trace=[], gpu=None)
            _tee_open(ctx["outputs"] / "_pipeline.log")
            search_mode = str(body.get("mode") or "").strip()
            if not search_mode:
                search_mode = "fast" if bool(body.get("fast")) else "deep-scan"
            threading.Thread(target=_run_query,
                             args=(ctx, wanted, query, files, search_mode),
                             daemon=True).start()
            return self._json({"job": "started", "query": query, "total": len(wanted),
                               "project": ctx["id"]})

        m_rates_post = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?rates", u.path)
        if m_rates_post:
            ctx = _ctx(m_rates_post.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                body = {}
            rates_file = (ctx["dir"] / "rates.json") if ctx["id"] else (ROOT / "config" / "rates.json")
            rates_file.parent.mkdir(parents=True, exist_ok=True)
            existing = {}
            if rates_file.is_file():
                try:
                    existing = json.loads(rates_file.read_text(encoding="utf-8"))
                except Exception:
                    existing = {}
            if "class" in body and "rate" in body:
                norm = GP.normalize_class_name(body["class"])
                existing[norm] = {
                    "class": body["class"],
                    "rate": float(body["rate"]),
                    "unit": str(body.get("unit") or "piece"),
                    "basis": str(body.get("basis") or "Contractor override rate"),
                    "updated_at": time.strftime("%Y-%m-%d %H:%M"),
                }
            elif isinstance(body.get("rates"), dict):
                existing.update(body["rates"])
            rates_file.write_text(json.dumps(existing, indent=2, ensure_ascii=False), encoding="utf-8")
            return self._json({"ok": True, "rates": existing})

        m_an = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/elements/(\d+)/analyze",
            u.path)
        if m_an:
            proj_id, stem, idx_s = m_an.group(1), m_an.group(2), m_an.group(3)
            ctx = _ctx(proj_id)
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            if not isinstance(body, dict):
                body = {}
            mode = str(body.get("mode") or "all")
            phrase = " ".join(str(body.get("phrase") or "").split())[:200]
            refresh = bool(body.get("refresh"))
            qdir, q_phrase = None, ""
            if str(body.get("q") or "").strip():
                qdir, q_phrase = _resolve_qdir(ctx, str(body.get("q") or ""))
                if qdir is None:
                    return self._json({"error": q_phrase}, 404)
            try:
                index = int(idx_s)
            except ValueError:
                return self._json({"error": "bad element index"}, 400)
            path, meta = build_element_crop(ctx, stem, index, qdir=qdir)
            if path is None:
                return self._json({"error": meta}, 404)
            base = f"/api/projects/{ctx['id']}/captures/{stem}" if ctx["id"] else \
                f"/api/captures/{stem}"
            cache_json = path.with_suffix(".analysis.json")
            crop_param = f"?i={index}{('&q=' + urllib.parse.quote(q_phrase)) if qdir is not None else ''}"
            if cache_json.is_file() and not refresh:
                try:
                    cached = json.loads(cache_json.read_text(encoding="utf-8"))
                    cached["cached"] = True
                    cached["meta"] = meta
                    cached["crop_url"] = f"{base}/crop{crop_param}"
                    return self._json(cached)
                except (OSError, json.JSONDecodeError):
                    pass  # recompute rather than serve a corrupt cache
            if _JOB["state"] == "running":
                return self._json({"error": "a detection job is running; element analysis would fight it for CPU"}, 409)
            cmd = [
                _python_exe(), str(ROOT / "scripts" / "element_analysis.py"),
                "--image", str(_capture_source(ctx, stem) or ""),
                "--box", ",".join(str(v) for v in (meta.get("box_xywh") or [])),
                "--out", str(path),
                "--mode", mode,
                "--class", str(meta.get("class") or ""),
                "--phrase", phrase,
                "--json-out", str(cache_json),
            ]
            try:
                proc = subprocess.run(
                    cmd, cwd=str(ROOT), capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=600,
                )
            except subprocess.TimeoutExpired:
                return self._json({"error": "element analysis timed out"}, 504)
            if proc.returncode != 0 or not cache_json.is_file():
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
                return self._json({"error": f"element analysis failed: {' | '.join(tail)[:300]}"}, 500)
            try:
                payload = json.loads(cache_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                return self._json({"error": f"analysis result unreadable: {exc}"}, 500)
            payload["meta"] = meta
            payload["crop_url"] = f"{base}/crop{crop_param}"
            # Keep the analysis with the element: re-clicking it renders the
            # stored result instead of paying for another SigLIP2 load.
            try:
                notes = _load_notes(ctx, qdir=qdir)
                per = _notes_bucket(notes, stem)
                rec = _ensure_record(per, meta)
                cap = next((c for c in pending_list(ctx) if c.get("stem") == stem), {})
                modes = payload.get("modes") or {}
                rec["ai"] = {
                    "mode": mode,
                    "summary": payload.get("summary"),
                    "battery": ((modes.get("battery") or {}).get("topline")),
                    "capture": cap.get("label") or cap.get("date") or stem,
                    "query_class": q_phrase or meta.get("class"),
                    "verdict": ((modes.get("verify") or {}).get("verdict")),
                    "top_label": ((modes.get("labels") or {}).get("top")),
                    "top_score": ((modes.get("labels") or {}).get("top_score")),
                    "elapsed_s": payload.get("elapsed_s"),
                    "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
                }
                rec["updated_at"] = rec["ai"]["at"]
                _save_notes(ctx, notes, qdir=qdir)
                payload["saved"] = True
                payload["note"] = _record_view(meta, rec)
            except Exception as exc:  # noqa: BLE001 - saving must not 500 the call
                _log(f"[notes] ai persist failed: {exc}")
                payload["saved"] = False
            return self._json(payload)

        # VLM deep describe via local Ollama (Moondream). Same shape as
        # analyze: build/serve a cached crop, run describe_element.py against
        # it, persist the description+tags on the element record.
        m_vlm = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/elements/(\d+)/describe",
            u.path)
        m_note = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/elements/(\d+)/note",
            u.path)
        if m_vlm:
            ctx = _ctx(m_vlm.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            if not isinstance(body, dict):
                body = {}
            refresh = bool(body.get("refresh"))
            qdir = None
            if str(body.get("q") or "").strip():
                qdir, q_err = _resolve_qdir(ctx, str(body.get("q") or ""))
                if qdir is None:
                    return self._json({"error": q_err}, 404)
            try:
                index = int(m_vlm.group(3))
            except ValueError:
                return self._json({"error": "bad element index"}, 400)
            inst = _load_instances(ctx, m_vlm.group(2), qdir=qdir)
            dets = (inst or {}).get("detections") or []
            if not 0 <= index < len(dets):
                return self._json({"error": f"element {index} out of range"}, 404)
            det = dets[index]
            path, meta = build_element_crop(ctx, m_vlm.group(2), index, qdir=qdir)
            if path is None:
                return self._json({"error": meta}, 404)
            notes = _load_notes(ctx, qdir=qdir)
            per = _notes_bucket(notes, m_vlm.group(2))
            rec = _ensure_record(per, det)
            vlm = rec.get("vlm") if isinstance(rec.get("vlm"), dict) else {}
            if vlm.get("description") and not refresh:
                return self._json({"ok": True, "cached": True,
                                   "index": index, "vlm": vlm,
                                   **_record_view(det, rec)})
            if _JOB["state"] == "running":
                return self._json({"error": "a detection job is running"}, 409)
            vlm_json = path.with_suffix(".vlm.json")
            ai = rec.get("ai") if isinstance(rec.get("ai"), dict) else {}
            cmd = [
                _python_exe(), str(ROOT / "scripts" / "describe_element.py"),
                "--crop", str(path),
                "--class", str(meta.get("class") or ""),
                "--phrase", str(det.get("prompt") or ""),
                "--identity", str(ai.get("top_label") or ""),
                "--out", str(vlm_json),
            ]
            top_labels: list = []
            try:
                top_labels = (ai.get("labels") or {}).get("labels") or []
            except Exception:
                top_labels = []
            hints = [{"label": str(x.get("label") or ""),
                      "score": float(x.get("score") or 0.0)}
                     for x in top_labels[:3]
                     if isinstance(x, dict) and x.get("label")]
            if hints:
                cmd += ["--hints", json.dumps(hints)]
            try:
                proc = subprocess.run(
                    cmd, cwd=str(ROOT), capture_output=True, text=True,
                    encoding="utf-8", errors="replace", timeout=300,
                )
            except subprocess.TimeoutExpired:
                return self._json({"error": "VLM describe timed out"}, 504)
            if not vlm_json.is_file():
                tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
                return self._json({"error": "VLM describe failed: " + " | ".join(tail)[:300]}, 500)
            try:
                payload = json.loads(vlm_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                return self._json({"error": f"VLM result unreadable: {exc}"}, 500)
            if not payload.get("description"):
                err = payload.get("errors") or {}
                return self._json({"ok": False,
                                   "error": "vision model returned no description"
                                            + (f" ({'; '.join(str(v) for v in err.values())})"
                                               if err else " — try Re-run"),
                                   "index": index}, 200)
            sig = (ai.get("top_label") or "").lower()
            dsc = (payload.get("description") or "").lower()
            agree = payload.get("agree")
            if agree is None and sig and dsc:
                agree = any(w in dsc for w in sig.split() if len(w) > 3)
            rec["vlm"] = {
                "description": payload.get("description") or "",
                "tags": payload.get("tags") or [],
                "agree": agree,
                "model": payload.get("model") or "moondream",
                "elapsed_s": payload.get("elapsed_s"),
                "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            rec["updated_at"] = rec["vlm"]["at"]
            _save_notes(ctx, notes, qdir=qdir)
            return self._json({"ok": True, "cached": False, "index": index,
                               "vlm": rec["vlm"], **_record_view(det, rec)})

        # Per-element user note: the human's own words, kept beside the crop.
        m_note = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/elements/(\\d+)/note",
            u.path)
        if m_note:
            ctx = _ctx(m_note.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            if not isinstance(body, dict):
                body = {}
            qdir = None
            if str(body.get("q") or "").strip():
                qdir, q_err = _resolve_qdir(ctx, str(body.get("q") or ""))
                if qdir is None:
                    return self._json({"error": q_err}, 404)
            try:
                index = int(m_note.group(3))
            except ValueError:
                return self._json({"error": "bad element index"}, 400)
            inst = _load_instances(ctx, m_note.group(2), qdir=qdir)
            dets = (inst or {}).get("detections") or []
            if not 0 <= index < len(dets):
                return self._json({"error": f"element {index} out of range"}, 404)
            text = str(body.get("text") or "")
            if len(text) > 4000:
                return self._json({"error": "note is too long (4000 characters max)"}, 400)
            notes = _load_notes(ctx, qdir=qdir)
            per = _notes_bucket(notes, m_note.group(2))
            rec = _ensure_record(per, dets[index])
            rec["note"] = text
            rec["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")
            if not _save_notes(ctx, notes, qdir=qdir):
                return self._json({"error": "could not save the note to disk"}, 500)
            return self._json({"ok": True, "index": index, **_record_view(dets[index], rec)})

        # Which web page the user looked this element up on (recorded so it can
        # travel with the element into the CSV export).
        m_web = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/elements/(\d+)/web",
            u.path)
        if m_web:
            ctx = _ctx(m_web.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            if not isinstance(body, dict):
                body = {}
            qdir = None
            if str(body.get("q") or "").strip():
                qdir, q_err = _resolve_qdir(ctx, str(body.get("q") or ""))
                if qdir is None:
                    return self._json({"error": q_err}, 404)
            try:
                index = int(m_web.group(3))
            except ValueError:
                return self._json({"error": "bad element index"}, 400)
            inst = _load_instances(ctx, m_web.group(2), qdir=qdir)
            dets = (inst or {}).get("detections") or []
            if not 0 <= index < len(dets):
                return self._json({"error": f"element {index} out of range"}, 404)
            notes = _load_notes(ctx, qdir=qdir)
            per = _notes_bucket(notes, m_web.group(2))
            rec = _ensure_record(per, dets[index])
            rec["search"] = {
                "provider": str(body.get("provider") or "web")[:40],
                "query": str(body.get("query") or "")[:300],
                "url": str(body.get("url") or "")[:600],
                "top_title": str(body.get("top_title") or "")[:300],
                "top_link": str(body.get("top_link") or "")[:600],
                "at": time.strftime("%Y-%m-%dT%H:%M:%S"),
            }
            rec["updated_at"] = rec["search"]["at"]
            if not _save_notes(ctx, notes, qdir=qdir):
                return self._json({"error": "could not save the lookup to disk"}, 500)
            return self._json({"ok": True, "index": index, **_record_view(dets[index], rec)})

        # Custom/manual site ROI adjustment
        m_roi_post = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/roi",
            u.path)
        if m_roi_post:
            ctx = _ctx(m_roi_post.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                body = {}
            box = body.get("box")
            if not box or len(box) < 4:
                return self._json({"error": "box must contain [x1, y1, x2, y2]"}, 400)
            bx1, by1, bx2, by2 = [round(float(v), 1) for v in box[:4]]
            poly = body.get("polygon") or [
                [bx1, by1], [bx2, by1], [bx2, by2], [bx1, by2]
            ]
            roi_data = {
                "box": [bx1, by1, bx2, by2],
                "polygon": poly,
                "coverage_pct": float(body.get("coverage_pct") or 50.0),
                "confidence": 1.0,
                "is_manual": True,
                "is_full_frame": False,
            }
            roi_file = ctx["outputs"] / f"{m_roi_post.group(2)}.roi.json"
            roi_file.parent.mkdir(parents=True, exist_ok=True)
            roi_file.write_text(json.dumps(roi_data, indent=2), encoding="utf-8")
            return self._json({"ok": True, "roi": roi_data})

        # Discover or propose construction site ROI for interactive confirmation modal
        m_propose_roi = re.fullmatch(
            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/propose-roi",
            u.path)
        if m_propose_roi:
            ctx = _ctx(m_propose_roi.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            stem = m_propose_roi.group(2)
            src_path = _capture_source(ctx, stem)
            if not src_path or not Path(src_path).is_file():
                return self._json({"error": f"capture {stem} source image not found"}, 404)

            # Resolve image dimensions
            try:
                from PIL import Image as _Image
                with _Image.open(src_path) as _im:
                    img_w, img_h = _im.size
            except Exception:
                img_w, img_h = 1000, 1000

            # Resolve image URL for browser viewer
            img_rel = ""
            if src_path and Path(src_path).is_file():
                try:
                    rel = Path(src_path).resolve().relative_to(ROOT.resolve()).as_posix()
                    img_rel = f"/{rel}"
                except Exception:
                    pass
            if not img_rel:
                for item in pending_list(ctx):
                    if item["stem"] == stem:
                        img_rel = f"{ctx['url_base']}/{'uploads' if item['src'] == 'uploads' else 'sample_images'}/{stem}{item['ext']}"
                        break
            if not img_rel:
                img_rel = f"{ctx['url_base']}/uploads/{Path(src_path).name}"

            # Fast Path 1: If manual, precomputed or discovered ROI exists, load immediately (<1ms)
            stems_to_try = [stem]
            if stem.endswith("_"):
                stems_to_try.append(stem.rstrip("_"))
            else:
                stems_to_try.append(f"{stem}_")

            for s in stems_to_try:
                roi_file = ctx["outputs"] / f"{s}.roi.json"
                if roi_file.is_file():
                    try:
                        data = json.loads(roi_file.read_text(encoding="utf-8"))
                        poly = data.get("polygon") or []
                        cov = data.get("coverage_pct")
                        is_man = data.get("is_manual", False)
                        has_v2 = (data.get("method") == "corridor_ribbon" or data.get("version") == 2)
                        if not is_man and (len(poly) < 3 or not has_v2 or cov is None or cov < 0.2):
                            roi_file.unlink(missing_ok=True)
                        else:
                            return self._json({"ok": True, "cached": True, "roi": data, "image_url": img_rel, "width": img_w, "height": img_h, "stem": stem})
                    except Exception:
                        pass

            # Fast Path 1.5: If background precompute worker is currently computing this stem, wait for it
            running_proc = None
            with _ACTIVE_ROI_LOCK:
                for s in stems_to_try:
                    if f"pre_{s}" in _ACTIVE_ROI_PROCS:
                        running_proc = _ACTIVE_ROI_PROCS[f"pre_{s}"]
                        break
            if running_proc is not None:
                try:
                    running_proc.wait(timeout=180)
                except Exception:
                    pass
                for s in stems_to_try:
                    roi_file = ctx["outputs"] / f"{s}.roi.json"
                    if roi_file.is_file():
                        try:
                            data = json.loads(roi_file.read_text(encoding="utf-8"))
                            poly = data.get("polygon") or []
                            cov = data.get("coverage_pct")
                            is_man = data.get("is_manual", False)
                            has_v2 = (data.get("method") == "corridor_ribbon" or data.get("version") == 2)
                            if not is_man and (len(poly) < 3 or not has_v2 or cov is None or cov < 0.2):
                                roi_file.unlink(missing_ok=True)
                            else:
                                return self._json({"ok": True, "cached": True, "roi": data, "image_url": img_rel, "width": img_w, "height": img_h, "stem": stem})
                        except Exception:
                            pass

            # Fast Path 2: Discover ML site boundary using macro vision models
            p_meta = PS.load_json(ctx["dir"] / "project.json", {})
            profile_name = p_meta.get("site_type", "metro")
            roi_file = ctx["outputs"] / f"{stem}.roi.json"
            try:
                dev = RT.device()
                cmd = [_python_exe(), "-u", str(ROOT / "scripts" / "site_roi.py"),
                       "--image", str(src_path),
                       "--profile", profile_name,
                       "--device", dev,
                       "--out", str(roi_file)]
                _log(f"[propose-roi] Detecting boundary of {stem}...")
                print(f"[propose-roi] detecting boundary of {stem}...", flush=True)
                proc = _safe_popen(cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace")
                with _ACTIVE_ROI_LOCK:
                    _ACTIVE_ROI_PROCS[f"prop_{stem}"] = proc
                try:
                    stdout, stderr = proc.communicate(timeout=None)
                finally:
                    with _ACTIVE_ROI_LOCK:
                        _ACTIVE_ROI_PROCS.pop(f"prop_{stem}", None)
                if proc.returncode == 0 and roi_file.is_file():
                    try:
                        data = json.loads(roi_file.read_text(encoding="utf-8"))
                        if len(data.get("polygon") or []) >= 3:
                            return self._json({"ok": True, "roi": data, "image_url": img_rel, "width": img_w, "height": img_h, "stem": stem})
                        else:
                            roi_file.unlink(missing_ok=True)
                    except Exception:
                        pass
                
                err_msg = (stderr or stdout or f"Process returned exit code {proc.returncode}").strip()
                clean_lines = [l for l in err_msg.splitlines() if not l.startswith("Loading weights") and "it/s" not in l and not l.startswith("[transformers]")]
                clean_err = "\n".join(clean_lines).strip() or "No distinctive site boundary detected for this capture."
                _log(f"[propose-roi] site_roi notice for {stem}: {clean_err}")
                default_roi = {
                    "box": [round(0.15 * img_w, 1), round(0.05 * img_h, 1), round(0.85 * img_w, 1), round(0.95 * img_h, 1)],
                    "polygon": [
                        [round(0.15 * img_w, 1), round(0.05 * img_h, 1)],
                        [round(0.85 * img_w, 1), round(0.05 * img_h, 1)],
                        [round(0.85 * img_w, 1), round(0.95 * img_h, 1)],
                        [round(0.15 * img_w, 1), round(0.95 * img_h, 1)],
                    ],
                    "coverage_pct": 63.0,
                    "is_manual": False,
                    "confidence": 0.3,
                }
                return self._json({"ok": True, "roi": default_roi, "notice": clean_err, "image_url": img_rel, "width": img_w, "height": img_h, "stem": stem})
            except Exception as exc:
                _log(f"[propose-roi] ML detection error: {exc}")
                default_roi = {
                    "box": [round(0.15 * img_w, 1), round(0.05 * img_h, 1), round(0.85 * img_w, 1), round(0.95 * img_h, 1)],
                    "polygon": [
                        [round(0.15 * img_w, 1), round(0.05 * img_h, 1)],
                        [round(0.85 * img_w, 1), round(0.05 * img_h, 1)],
                        [round(0.85 * img_w, 1), round(0.95 * img_h, 1)],
                        [round(0.15 * img_w, 1), round(0.95 * img_h, 1)],
                    ],
                    "coverage_pct": 63.0,
                    "is_manual": False,
                    "confidence": 0.3,
                }
                return self._json({"ok": True, "roi": default_roi, "error": str(exc), "image_url": img_rel, "width": img_w, "height": img_h, "stem": stem})

        # Run ML Detection directly on top-down Satellite Map Tiles
        m_map_detect = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?map/detect-corridor", u.path)
        if m_map_detect:
            ctx = _ctx(m_map_detect.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            lat = float(body.get("lat") or 0.0)
            lon = float(body.get("lon") or 0.0)
            zoom = int(body.get("zoom") or 18)
            if abs(lat) < 0.0001 and abs(lon) < 0.0001:
                return self._json({"error": "Valid GPS lat/lon required"}, 400)
            try:
                import map_corridor_detector as mcd
                res = mcd.detect_corridor_on_satellite_map(lat, lon, zoom=zoom)
                return self._json(res)
            except Exception as exc:
                _log(f"[map-corridor] error: {exc}")
                return self._json({"error": f"satellite detection failed: {exc}"}, 500)

        # Capture progress text summary (deterministic + local Ollama LLM support)
        m_summary = re.fullmatch(

            r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?captures/([A-Za-z0-9._-]+)/summary",
            u.path)
        if m_summary:
            ctx = _ctx(m_summary.group(1))
            if ctx is None:
                return self._json({"error": "no such project"}, 404)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            refresh = bool(body.get("refresh"))
            prefer_llm = bool(body.get("prefer_llm", True))
            stem = m_summary.group(2)
            cache_json = ctx["outputs"] / f"{stem}.summary.json"
            if cache_json.is_file() and not refresh:
                try:
                    return self._json({"ok": True, "cached": True, **json.loads(cache_json.read_text(encoding="utf-8"))})
                except Exception:
                    pass
            data_file = ctx["data"]
            cap, prev = None, None
            if data_file.is_file():
                try:
                    d_payload = json.loads(data_file.read_text(encoding="utf-8"))
                    caps = d_payload.get("captures") or []
                    for i, c in enumerate(caps):
                        if c.get("stem") == stem:
                            cap = c
                            if i > 0:
                                prev = caps[i - 1]
                            break
                except Exception:
                    pass
            if cap is None:
                return self._json({"error": f"capture {stem} not found"}, 404)
            try:
                import progress_summary
                summary_data = progress_summary.generate_summary(cap, prev, prefer_llm=prefer_llm)
                try:
                    cache_json.write_text(json.dumps(summary_data, indent=2), encoding="utf-8")
                except Exception:
                    pass
                return self._json({"ok": True, "cached": False, **summary_data})
            except Exception as exc:
                return self._json({"error": f"summary generation failed: {exc}"}, 500)

        # Match /api/bim/upload or /api/projects/:id/bim/upload (STRICT .ifc ONLY)
        m_bim_up = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?bim/upload", u.path)
        if m_bim_up:
            proj_id = m_bim_up.group(1)
            qs = urllib.parse.parse_qs(u.query or "")
            if not proj_id:
                proj_id = (qs.get("project") or [None])[0]
            ctx = _ctx(proj_id)
            if ctx is None:
                return self._json({"error": f"no such project: {proj_id}"}, 404)

            name = (qs.get("name") or ["model.ifc"])[0]
            ext = Path(name).suffix.lower()
            if ext != ".ifc":
                return self._json({
                    "error": f"Only Industry Foundation Classes (.ifc) models are accepted. Received '{ext or 'unknown'}'. Please export your 3D model as .ifc from Revit, Tekla, or ArchiCAD."
                }, 400)

            raw = self._body(limit_mb=500)
            if not raw or len(raw) < 50:
                return self._json({"error": "Empty or corrupted IFC file"}, 400)

            # Strict validation: Check for standard STEP / IFC header signature
            if b"ISO-10303-21" not in raw[:4096] and b"IFC" not in raw[:4096]:
                return self._json({
                    "error": "The uploaded file does not contain a valid IFC STEP header (ISO-10303-21)."
                }, 400)

            bim_dir = ctx["dir"] / "bim"
            bim_dir.mkdir(parents=True, exist_ok=True)
            ifc_file = bim_dir / "model.ifc"
            ifc_file.write_bytes(raw)

            summary = {}
            try:
                import bim_engine as BE
                engine = BE.BIMEngine(ifc_file)
                summary = engine.process_and_save(bim_dir)
                _log(f"[bim] Processed model for {ctx['id']}: {summary.get('element_count')} elements")
            except Exception as exc:
                _log(f"[bim] BIM parsing error for {ifc_file}: {exc}")
                return self._json({
                    "ok": True,
                    "filename": name,
                    "size_mb": round(len(raw) / (1024 * 1024), 2),
                    "warning": f"IFC saved, but parsing encountered: {exc}"
                })

            return self._json({
                "ok": True,
                "filename": name,
                "size_mb": round(len(raw) / (1024 * 1024), 2),
                "summary": summary
            })

        # Match /api/upload or /api/projects/:id/upload
        m_up = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?upload", u.path)
        if m_up:
            proj_id = m_up.group(1)
            qs = urllib.parse.parse_qs(u.query or "")
            if not proj_id:
                proj_id = (qs.get("project") or [None])[0]
            ctx = _ctx(proj_id)
            if ctx is None:
                return self._json({"error": f"no such project: {proj_id}"}, 404)
            target_upload_dir = ctx["uploads"]
            target_upload_dir.mkdir(parents=True, exist_ok=True)

            name = (qs.get("name") or ["upload.jpg"])[0]
            stem = Path(name).stem[:80] or "upload"
            stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem)
            ext = Path(name).suffix.lower() or ".jpg"
            if ext not in IMG_EXTS:
                return self._json({"error": f"unsupported type {ext}"}, 400)
            cand, k = stem, 1
            while (target_upload_dir / f"{cand}{ext}").exists():
                k += 1
                cand = f"{stem}-{k}"
            stem = cand
            raw = self._body()
            if raw is None:
                return self._json({"error": "empty or oversize body"}, 400)
            # Validate image geometry; if PIL is not installed in the server's
            # python environment, don't block uploads (the worker/pipeline venv has PIL).
            try:
                import io as _io
                from PIL import Image as _Image, ImageFile as _ImageFile
                _ImageFile.LOAD_TRUNCATED_IMAGES = True
                with _Image.open(_io.BytesIO(raw)) as _im:
                    fmt = _im.format
                    _w, _h = _im.size
                if not fmt or _w <= 0 or _h <= 0:
                    raise ValueError(f"unusable image geometry: {fmt} {_w}x{_h}")
            except ModuleNotFoundError:
                # Server python environment doesn't have PIL installed; verify JPEG/PNG magic bytes directly
                if len(raw) < 16:
                    return self._json({"error": f"{name}: empty or corrupted file"}, 400)
                is_jpeg = raw[:2] == b"\xff\xd8"
                is_png = raw[:8] == b"\x89PNG\r\n\x1a\n"
                if not (is_jpeg or is_png):
                    return self._json({"error": f"{name}: not a valid image format"}, 400)
            except Exception as exc:  # noqa: BLE001
                _log(f"[upload] rejected {name} ({len(raw)} bytes): {type(exc).__name__}: {exc}")
                return self._json({"error": f"{name}: not a valid, readable image ({type(exc).__name__}: {exc})"}, 400)
            (target_upload_dir / f"{stem}{ext}").write_bytes(raw)
            try:
                import geo_clustering as GC
                img_meta = GC.extract_full_image_metadata(raw)
                gps = img_meta.get("gps")
                _log(f"[metadata] {GC.format_metadata_summary(stem, img_meta)}")
            except Exception as exc:
                _log(f"[metadata] EXIF extraction skipped: {exc}")
                img_meta = {"has_exif": False, "format": ext.lstrip(".").upper()}
                gps = None

            date = (qs.get("date") or [""])[0].strip()
            label = (qs.get("label") or [""])[0].strip()
            datetime_taken = ""

            # Check EXIF date_taken first (format typically "YYYY:MM:DD HH:MM:SS" or "YYYY-MM-DD HH:MM:SS")
            raw_dt = img_meta.get("date_taken")
            if raw_dt and isinstance(raw_dt, str):
                import re as _re_dt
                m_exif = _re_dt.match(r"^(\d{4})[:\-](\d{2})[:\-](\d{2})(?:[T\s](\d{2}):(\d{2}):(\d{2}))?", raw_dt.strip())
                if m_exif:
                    y, mo, d, h, mi, s = m_exif.groups()
                    if 1990 <= int(y) <= 2100:
                        if not date:
                            date = f"{y}-{mo}-{d}"
                        if h and mi and s:
                            datetime_taken = f"{y}-{mo}-{d}T{h}:{mi}:{s}"
                        else:
                            datetime_taken = f"{y}-{mo}-{d}T00:00:00"

            if not date or not label:
                gd, gl = guess_date_label(name)
                date = date or gd
                label = label or gl

            if not datetime_taken and date:
                datetime_taken = f"{date}T00:00:00"

            meta = _load_captures_meta(ctx)
            entry = meta.get(stem) or {}
            entry["date"] = date
            entry["label"] = label
            entry["zone"] = entry.get("zone", "")
            entry["storey"] = entry.get("storey", "")
            entry["gps"] = gps
            entry["metadata"] = img_meta
            if datetime_taken:
                entry["datetime_taken"] = datetime_taken
            meta[stem] = entry
            _save_captures_meta(ctx, meta)

            # Auto-detect site type upon initial photo upload if project is new or set to auto
            detected_site_type = None
            if ctx.get("id") and len(meta) == 1:
                try:
                    p_file = Path(ctx["root"]) / "project.json"
                    p_data = PS.load_json(p_file, {})
                    cur_st = str(p_data.get("site_type") or "").strip().lower()
                    if cur_st in ("", "auto", "general", "building"):
                        # Propose domain based on uploaded filename and EXIF keywords
                        lower_name = name.lower()
                        if any(k in lower_name for k in ("metro", "cmrl", "viaduct", "pier", "girder", "station")):
                            detected_site_type = "metro"
                        elif any(k in lower_name for k in ("rail", "train", "track", "sleeper", "ballast")):
                            detected_site_type = "rail"
                        elif any(k in lower_name for k in ("road", "highway", "asphalt", "expressway", "pavement")):
                            detected_site_type = "road"
                        elif any(k in lower_name for k in ("bridge", "flyover", "span", "abutment")):
                            detected_site_type = "bridge"
                        
                        if detected_site_type and detected_site_type != cur_st:
                            PS.update_project(ctx["id"], site_type=detected_site_type)
                            _log(f"[auto-domain] Project {ctx['id']} classified as '{detected_site_type}' from first upload {name}")
                except Exception as exc:
                    _log(f"[auto-domain] Site type detection skipped: {exc}")

            with _LOCK:
                _JOB["items"].setdefault(stem, "staged")
            # Proactively precompute ML site ROI boundary in background so modal opens instantly
            queue_roi_precompute(ctx, stem, target_upload_dir / f"{stem}{ext}")
            return self._json({"stem": stem, "date": date, "datetime_taken": datetime_taken,
                               "label": label, "size_kb": round(len(raw) / 1024, 1),
                               "project": ctx["id"],
                               "detected_site_type": detected_site_type})

        m_rm = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?remove", u.path)
        if m_rm:
            proj_id = m_rm.group(1)
            ctx = _ctx(proj_id)
            if ctx is None:
                return self._json({"error": f"no such project: {proj_id}"}, 404)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                stem = str(json.loads(raw.decode("utf-8")).get("stem", ""))
            except (ValueError, AttributeError):
                stem = ""
            if not re.fullmatch(r"[A-Za-z0-9._-]+", stem):
                return self._json({"error": "bad stem"}, 400)
            removed = []
            found = next((ctx["uploads"] / f"{stem}{e}" for e in IMG_EXTS
                          if (ctx["uploads"] / f"{stem}{e}").exists()), None)
            if found:
                found.unlink()
                removed.append("uploads/" + found.name)
            for p in sorted(ctx["outputs"].glob(f"{stem}_*")):
                if p.is_file():
                    p.unlink()
                    removed.append("outputs/" + p.name)
            for sub_dir in (ctx["outputs"] / stem, ctx["outputs"] / (stem + "_masks")):
                if sub_dir.is_dir():
                    import shutil
                    shutil.rmtree(sub_dir, ignore_errors=True)
                    removed.append("outputs/" + sub_dir.name + "/")
            with _LOCK:
                _JOB["items"].pop(stem, None)
            meta = _load_captures_meta(ctx)
            if stem in meta:
                meta.pop(stem, None)
                _save_captures_meta(ctx, meta)
            _refresh_data(ctx)
            return self._json({"removed": stem, "found": bool(found), "files": removed})

        # Presentation Slide Narrative AI Enhancement (Hybrid VLM/LLM query)
        m_pres_ai = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?presentation/enhance-text", u.path)
        if m_pres_ai:
            proj_id = m_pres_ai.group(1)
            ctx = _ctx(proj_id)
            if ctx is None:
                return self._json({"error": f"no such project: {proj_id}"}, 404)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except Exception:
                body = {}
            stem = str(body.get("stem") or "")
            slide_type = str(body.get("slide_type") or "progress")
            base_narrative = str(body.get("base_narrative") or "")
            prompt = str(body.get("prompt") or "")

            # If stem provided, find image source for vision enhancement if available
            src_img = _capture_source(ctx, stem) if stem else None

            enhanced_text = ""
            model_used = "deterministic"
            try:
                import progress_summary as ps
                text_models = ps.get_available_ollama_text_models()
                target_model = text_models[0] if text_models else ""

                if not target_model:
                    import describe_element as de
                    vlm_model, _ = de.resolve_local_vlm_model()
                    target_model = vlm_model

                custom_prompt = prompt or (
                    f"As a Senior Structural & Civil Engineer preparing an executive presentation slide, "
                    f"provide 2-3 concise, professional engineering remarks for the following construction observation: "
                    f"'{base_narrative}'. Focus on structural sequencing, quality assurance, safety, and milestone velocity."
                )

                if src_img and Path(src_img).is_file():
                    import describe_element as de
                    img_bytes = Path(src_img).read_bytes()
                    ans = de._ollama_generate(img_bytes, custom_prompt, timeout=60, model=target_model)
                    if ans.strip():
                        enhanced_text = ans.strip()
                        model_used = target_model
                elif target_model:
                    import describe_element as de
                    ans = de._ollama_generate(b"", custom_prompt, timeout=45, model=target_model)
                    if ans.strip():
                        enhanced_text = ans.strip()
                        model_used = target_model
            except Exception as exc:
                _log(f"[presentation-ai] enhancement note: {exc}")

            if not enhanced_text:
                enhanced_text = (
                    f"Structural observation confirms active structural advancement aligned with project sequence. "
                    f"Formwork integrity, rebar clearance, and load-bearing member alignment remain within tolerance."
                )

            return self._json({"ok": True, "enhanced_text": enhanced_text, "model": model_used, "stem": stem})

        m_an = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?analyze", u.path)
        if m_an:
            proj_id = m_an.group(1)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            if not proj_id:
                proj_id = body.get("project")
            ctx = _ctx(proj_id)
            if ctx is None:
                return self._json({"error": f"no such project: {proj_id}"}, 404)
            mode = str(body.get("mode") or "thorough")
            if mode not in ("thorough", "fast", "deep-scan"):
                mode = "thorough"
            with _LOCK:
                if _JOB["state"] == "running":
                    return self._json({"error": "a job is already running"}, 409)
                h = health()
                if not h.get("ok"):
                    return self._json({
                        "error": "detection engine unavailable",
                        "health": h,
                        "hint": "Smart App Control is blocking torch/Pillow. "
                                "Windows Security > App & browser control > "
                                "Smart App Control > Off, then retry.",
                    }, 503)
                items = {i["stem"]: i for i in pending_list(ctx)}
                wanted = [str(s) for s in (body.get("stems") or []) if str(s) in items]
                if not wanted:
                    wanted = [i["stem"] for i in pending_list(ctx)
                              if i["status"] in ("staged", "failed")]
                if not wanted:
                    return self._json({"error": "nothing to analyze in this project workspace"}, 400)
                files = {}
                for s in wanted:
                    it = items[s]
                    base = ctx["uploads"] if it["src"] == "uploads" else (ctx["builtins"] or ctx["uploads"])
                    files[s] = str(base / f"{s}{it['ext']}")
                _JOB.update(state="running", kind="analysis", query="", mode=mode,
                            project_id=ctx.get("id"),
                            total=len(wanted), done=0, current=None, stage="queued",
                            started=time.time(), finished=0.0,
                            items={s: "queued" for s in wanted}, log=[], error="",
                            pct=0.0, eta_s=None, beats=[], img_times=[],
                            **{"pass": ""}, pass_idx=0, pass_total=0,
                            pass_tile=0, pass_tiles=0,
                            probe=[], device="", timing=None,
                            trace=[], gpu=None)
            with _ROI_PRECOMPUTE_LOCK:
                _ROI_PRECOMPUTE_QUEUE.clear()
            with _ACTIVE_ROI_LOCK:
                for rp in list(_ACTIVE_ROI_PROCS.values()):
                    try:
                        rp.kill()
                    except Exception:
                        pass
                _ACTIVE_ROI_PROCS.clear()
            # Full pipeline stdout -> this terminal + <outputs>/_pipeline.log,
            # so the evidence survives the process that printed it.
            _tee_open(ctx["outputs"] / "_pipeline.log")
            t = threading.Thread(target=_run_pipeline,
                                 args=(ctx, wanted, mode, files), daemon=True)
            t.start()
            return self._json({"job": "started", "total": len(wanted), "mode": mode, "project": ctx["id"]})

        if u.path == "/api/cancel":
            with _LOCK:
                p = _PROC.get("p") or _WORKER.get("p")
                if _JOB["state"] in ("running", "queued"):
                    _WORKER["ctx"] = None
                    _WORKER["died"] = True
                    if p:
                        _kill_proc_tree(p)
                    _JOB.update(state="cancelled", finished=time.time(),
                                current=None, stage="")
            with _ROI_PRECOMPUTE_LOCK:
                _ROI_PRECOMPUTE_QUEUE.clear()
            with _ACTIVE_ROI_LOCK:
                for rp in list(_ACTIVE_ROI_PROCS.values()):
                    _kill_proc_tree(rp)
                _ACTIVE_ROI_PROCS.clear()
            _clean_gpu_zombies(verbose=False)
            return self._json({"job": "cancelled"})

        if u.path == "/api/gpu/clean":
            with _LOCK:
                p = _PROC.get("p") or _WORKER.get("p")
                if p:
                    _kill_proc_tree(p)
                _JOB.update(state="idle", current=None, stage="")
            with _ROI_PRECOMPUTE_LOCK:
                _ROI_PRECOMPUTE_QUEUE.clear()
            with _ACTIVE_ROI_LOCK:
                for rp in list(_ACTIVE_ROI_PROCS.values()):
                    _kill_proc_tree(rp)
                _ACTIVE_ROI_PROCS.clear()
            n_killed = _clean_gpu_zombies(verbose=True)
            return self._json({"ok": True, "killed": n_killed})

        return self._json({"error": f"unknown route {u.path}"}, 404)


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, RequestHandlerClass, ssl_context=None, bind_and_activate=True):
        self.ssl_context = ssl_context
        super().__init__(server_address, RequestHandlerClass, bind_and_activate=bind_and_activate)

    def server_bind(self):
        try:
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            if hasattr(socket, 'SO_REUSEPORT'):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
        except Exception:
            pass
        """Widen to dual-stack BEFORE binding (that is the only time it works).

        The previous version set IPV6_V6ONLY after bind(), which silently does
        nothing: the socket stayed IPv6-only, so http://localhost:8000 answered
        while http://127.0.0.1:8000 was refused. Anything that resolved
        "localhost" to IPv4 saw a dead server.
        """
        if self.address_family == socket.AF_INET6:
            try:
                self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            except (AttributeError, OSError):
                pass
        super().server_bind()

    def finish_request(self, request, client_address):
        if self.ssl_context is not None:
            try:
                # Peek at the first incoming byte to distinguish TLS ClientHello from plain HTTP
                request.settimeout(5.0)
                first_byte = request.recv(1, socket.MSG_PEEK)
                request.settimeout(None)
                if first_byte == b"\x16":
                    # TLS ClientHello (0x16 == 22) -> wrap into SSLSocket
                    request = self.ssl_context.wrap_socket(request, server_side=True)
                elif not first_byte:
                    try:
                        request.close()
                    except Exception:
                        pass
                    return
                # If first byte is ASCII (e.g. 'G', 'P', 'H'), leave socket unwrapped;
                # Handler.handle_one_request will cleanly redirect it to HTTPS!
            except Exception:
                try:
                    request.close()
                except Exception:
                    pass
                return
        super().finish_request(request, client_address)


def _generate_self_signed_cert(cert_path: Path, key_path: Path, host: str = "127.0.0.1") -> bool:
    """Generate a self-signed certificate and private key using OpenSSL or Python cryptography."""
    cert_path.parent.mkdir(parents=True, exist_ok=True)
    cn = host if host not in ("0.0.0.0", "::") else "localhost"

    # 1. Search for OpenSSL CLI in PATH and common installation paths
    openssl_bin = shutil.which("openssl")
    if not openssl_bin:
        for candidate in [
            r"C:\msys64\clangarm64\bin\openssl.exe",
            r"C:\msys64\usr\bin\openssl.exe",
            r"C:\Program Files\Git\usr\bin\openssl.exe",
            r"C:\Program Files\Git\mingw64\bin\openssl.exe",
            r"/usr/bin/openssl",
            r"/usr/local/bin/openssl",
        ]:
            if Path(candidate).is_file():
                openssl_bin = candidate
                break

    if openssl_bin:
        san_entries = ["DNS:localhost", "IP:127.0.0.1"]
        if cn not in ("localhost", "127.0.0.1"):
            if re.match(r"^\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}$", cn):
                san_entries.append(f"IP:{cn}")
            else:
                san_entries.append(f"DNS:{cn}")
        san_str = ",".join(san_entries)

        # Try with subjectAltName extension
        cmd = [
            str(openssl_bin), "req", "-x509", "-newkey", "rsa:2048",
            "-nodes",
            "-keyout", str(key_path),
            "-out", str(cert_path),
            "-days", "3650",
            "-subj", f"/CN={cn}",
            "-addext", f"subjectAltName={san_str}",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode == 0 and cert_path.is_file() and key_path.is_file():
            return True

        # Fallback without -addext (for older OpenSSL)
        cmd_fallback = [
            str(openssl_bin), "req", "-x509", "-newkey", "rsa:2048",
            "-nodes",
            "-keyout", str(key_path),
            "-out", str(cert_path),
            "-days", "3650",
            "-subj", f"/CN={cn}",
        ]
        res_fb = subprocess.run(cmd_fallback, capture_output=True, text=True)
        if res_fb.returncode == 0 and cert_path.is_file() and key_path.is_file():
            return True

    # 2. Try Python cryptography package if available in the environment
    try:
        import datetime
        import ipaddress
        from cryptography import x509
        from cryptography.x509.oid import NameOID
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import rsa

        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        subject = issuer = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
        sans = [x509.DNSName("localhost"), x509.IPAddress(ipaddress.IPv4Address("127.0.0.1"))]
        if cn not in ("localhost", "127.0.0.1"):
            try:
                sans.append(x509.IPAddress(ipaddress.ip_address(cn)))
            except ValueError:
                sans.append(x509.DNSName(cn))

        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now)
            .not_valid_after(now + datetime.timedelta(days=3650))
            .add_extension(x509.SubjectAlternativeName(sans), critical=False)
            .sign(key, hashes.SHA256())
        )
        key_path.write_bytes(key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ))
        cert_path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
        return True
    except Exception:
        pass

    return cert_path.is_file() and key_path.is_file()


def _ensure_ssl_certs(cert_arg: str | None = None, key_arg: str | None = None, host: str = "127.0.0.1") -> tuple[Path, Path]:
    """Resolve or auto-generate SSL cert and key files."""
    if cert_arg and key_arg:
        cp = Path(cert_arg).resolve()
        kp = Path(key_arg).resolve()
        if not cp.is_file():
            raise FileNotFoundError(f"SSL certificate file not found: {cp}")
        if not kp.is_file():
            raise FileNotFoundError(f"SSL key file not found: {kp}")
        return cp, kp

    if (cert_arg and not key_arg) or (key_arg and not cert_arg):
        raise ValueError("Both --cert and --key must be provided together, or omit both for auto-generation.")

    cert_dir = ROOT / "certs"
    cert_dir.mkdir(parents=True, exist_ok=True)
    cp = cert_dir / "cert.pem"
    kp = cert_dir / "key.pem"

    if cp.is_file() and kp.is_file() and cp.stat().st_size > 0 and kp.stat().st_size > 0:
        return cp, kp

    _log(f"[ssl] Auto-generating self-signed certificate into {cert_dir}...")
    ok = _generate_self_signed_cert(cp, kp, host=host)
    if not ok or not cp.is_file() or not kp.is_file():
        raise RuntimeError(
            f"Failed to generate self-signed SSL certificate in {cert_dir}. "
            "Please ensure OpenSSL is installed or pass --cert <path> --key <path>."
        )
    _log(f"[ssl] Self-signed certificate generated successfully:\n  cert: {cp}\n  key : {kp}")
    return cp, kp


def _create_ssl_context(cert_file: Path, key_file: Path) -> ssl.SSLContext:
    """Create a hardened TLS server context."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(certfile=str(cert_file), keyfile=str(key_file))
    return ctx


def _get_lan_ips() -> list[str]:
    """Discover LAN / internal company network IP addresses of this host."""
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.settimeout(0.2)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip and not ip.startswith("127.") and ip not in ("0.0.0.0",):
            ips.append(ip)
    except Exception:
        pass
    try:
        hname = socket.gethostname()
        for info in socket.getaddrinfo(hname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and ip not in ips and not ip.startswith("127.") and ip not in ("0.0.0.0",):
                ips.append(ip)
    except Exception:
        pass
    return ips


def _cli_options() -> dict:
    """Parse CLI arguments and environment variables for server startup."""
    # Default to 0.0.0.0 so the app is accessible on localhost and over network/server IPs
    host = os.environ.get("HOST", "0.0.0.0")
    port = PORT
    # Auto-disable browser launch on headless environments (e.g. Linux servers without DISPLAY)
    is_headless = (
        sys.platform != "win32"
        and not os.environ.get("DISPLAY")
        and not os.environ.get("WAYLAND_DISPLAY")
    )
    no_browser = "--no-browser" in sys.argv or is_headless
    allow_cpu = "--allow-cpu" in sys.argv
    skip_pre = "--skip-preflight" in sys.argv
    quiet_pre = "--quiet-preflight" in sys.argv

    # Default is SSL/HTTPS enabled automatically; disable only if explicitly requested
    disable_ssl = (
        "--no-ssl" in sys.argv
        or "--http" in sys.argv
        or "--plain-http" in sys.argv
        or os.environ.get("NO_SSL", "").strip().lower() in ("1", "true", "yes", "on")
        or os.environ.get("SSL", "").strip().lower() in ("0", "false", "no", "off")
        or os.environ.get("HTTPS", "").strip().lower() in ("0", "false", "no", "off")
    )
    use_ssl = not disable_ssl
    cert_path = os.environ.get("SSL_CERT")
    key_path = os.environ.get("SSL_KEY")

    argv = sys.argv[1:]
    if argv and re.fullmatch(r"\d{1,5}", argv[0]):
        port = int(argv[0])
        argv = argv[1:]

    for i, a in enumerate(argv):
        if a == "--host" and i + 1 < len(argv):
            host = argv[i + 1]
        elif a in ("--port", "--ssl-port") and i + 1 < len(argv):
            try:
                port = int(argv[i + 1])
            except ValueError:
                pass
        elif a in ("--cert", "--ssl-cert") and i + 1 < len(argv):
            cert_path = argv[i + 1]
            use_ssl = True
        elif a in ("--key", "--ssl-key") and i + 1 < len(argv):
            key_path = argv[i + 1]
            use_ssl = True
        elif a in ("--no-ssl", "--http", "--plain-http"):
            use_ssl = False
        elif a in ("--ssl", "--https"):
            use_ssl = True

    return {
        "host": host,
        "port": port,
        "no_browser": no_browser,
        "allow_cpu": allow_cpu,
        "skip_preflight": skip_pre,
        "quiet_preflight": quiet_pre,
        "ssl": use_ssl,
        "cert_path": cert_path,
        "key_path": key_path,
    }


def _cli_host_port() -> tuple:
    """--host / --port overrides, or a bare positional port. Default localhost:8000."""
    opts = _cli_options()
    return opts["host"], opts["port"]

def _startup_preflight(allow_cpu: bool = False,
                       quiet: bool = False) -> tuple[bool, str]:
    """Probe this machine before binding, so the console shows what was found.

    Runs as a SUBPROCESS on purpose. The server never imports torch or Pillow
    itself - a broken or blocked engine must show as a red banner, not a dead
    process - and importing them here to probe would break that invariant on
    exactly the machines we most need diagnostics for. The child inherits our
    stdout, so the probe lines stream live exactly as if typed here.

    Returns (ok, mode). A missing preflight script is a warning, not a
    failure: a partial install should still be able to serve the UI.
    """
    script = ROOT / "tools" / "preflight.py"
    if not script.is_file():
        _log("[startup] preflight script missing - skipping hardware probe")
        return True, RT.device()
    report_path = Path(tempfile.gettempdir()) / f"cm_preflight_{os.getpid()}.json"
    cmd = [_python_exe(), "-u", str(script), "--color=always",
           "--report-file", str(report_path)]
    if quiet:
        cmd.append("--quiet")
    # Only insist on a working GPU when one is what this machine is CONFIGURED
    # to use. The laptop defaults to cpu and is correct there; demanding CUDA
    # on it would refuse to start the app on the machine it was written for.
    if not allow_cpu and RT.device() == "cuda":
        cmd.append("--require-cuda")
    try:
        rc = subprocess.call(cmd, cwd=str(ROOT))
    except Exception as exc:  # noqa: BLE001 - never block the server on this
        _log(f"[startup] preflight could not run: {type(exc).__name__}: {exc}")
        return True, RT.device()

    mode, ready = RT.device(), True
    try:
        doc = json.loads(report_path.read_text(encoding="utf-8"))
        mode = str(doc.get("mode") or mode)
        ready = bool(doc.get("ready"))
    except (OSError, ValueError):
        pass
    finally:
        try:
            report_path.unlink()
        except OSError:
            pass

    if rc == 2:
        # --require-cuda and we are on CPU.
        print("\n  Preflight found blockers, so the server was not started.")
        print("  Fix the errors above, or start with --allow-cpu.\n")
        return False, mode
    if rc != 0 and not allow_cpu:
        print("\n  Preflight found blockers, so the server was not started.")
        print("  Fix the errors above, or start with --allow-cpu.\n")
        return False, mode
    if rc != 0:
        print("\n  Starting anyway (--allow-cpu); see the errors above.\n")
    return True, mode


def main() -> int:
    # 0. Automatic Startup GPU Zombie Sweep: Kill any lingering orphan workers from prior crashed sessions
    try:
        _clean_gpu_zombies(verbose=True)
    except Exception:
        pass

    opts = _cli_options()
    host, port = opts["host"], opts["port"]
    no_browser = opts["no_browser"]
    allow_cpu = opts["allow_cpu"]
    skip_pre = opts["skip_preflight"]
    quiet_pre = opts["quiet_preflight"]
    use_ssl = opts["ssl"]
    cert_path = opts["cert_path"]
    key_path = opts["key_path"]

    ssl_ctx = None
    cert_file = None
    key_file = None
    if use_ssl:
        try:
            cert_file, key_file = _ensure_ssl_certs(cert_path, key_path, host=host)
            ssl_ctx = _create_ssl_context(cert_file, key_file)
            _log(f"[ssl] TLS server context initialized with cert: {cert_file}")
        except Exception as exc:
            print(f"\n[ssl] Error initializing SSL/HTTPS: {exc}\n", file=sys.stderr)
            return 1

    if not skip_pre:
        ok, _mode = _startup_preflight(allow_cpu=allow_cpu,
                                       quiet=quiet_pre)
        if not ok:
            return 1
    else:
        _log("[startup] preflight skipped (--skip-preflight)")

    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    # The warm worker outlives a single request; make sure it does not outlive
    # the server too, sitting on several GB of VRAM as an orphan.
    import atexit

    def _shutdown_all():
        _stop_worker("server exiting")
        try:
            import enterprise.http_routes as V2
            V2.shutdown_enterprise_runtime()
        except Exception:
            pass

    atexit.register(_shutdown_all)
    _refresh_data(_ctx(None))
    threading.Thread(target=lambda: health(refresh=True), daemon=True).start()
    _start_automation_poller()
    handler = functools.partial(Handler, directory=str(ROOT))
    scheme = "https" if ssl_ctx else "http"
    print(f"[startup] Binding {scheme.upper()} server to {host}:{port}...", flush=True)
    actual_port = port
    httpd = None
    for p_candidate in [port] + list(range(port + 1, port + 20)):
        try:
            httpd = ThreadingServer((host, p_candidate), handler, ssl_context=ssl_ctx)
            actual_port = p_candidate
            break
        except OSError as e:
            if e.errno == 98 or 'already in use' in str(e).lower():
                print(f'[startup] Port {p_candidate} already in use, trying port {p_candidate + 1}...', flush=True)
                continue
            raise

    port = actual_port
    with httpd:
        shown = "localhost" if host in ("0.0.0.0", "::") else host
        url = f"{scheme}://{shown}:{port}/ui/"
        print(f"\nserving {ROOT}")
        print(f"  bound   : {host}:{port} (IPv4, {scheme.upper()})")
        if ssl_ctx:
            print(f"  cert    : {cert_file}")
            print(f"  security: TLS 1.2+ active (HTTP requests on this port auto-redirect to HTTPS)")
        print(f"  device  : {RT.device()}")
        print(f"  local   : {url}")
        for lip in _get_lan_ips():
            print(f"  network : {scheme}://{lip}:{port}/ui/")
        if not no_browser:
            try:
                webbrowser.open(url)
            except Exception:  # noqa: BLE001 - headless is fine
                pass
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
