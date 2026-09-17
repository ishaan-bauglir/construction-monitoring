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

Open http://localhost:8000/ui/
"""

from __future__ import annotations

import functools
import http.server
import json
import os
import re
import socketserver
import subprocess
import sys
import threading
import time
import urllib.parse
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

PORT = 8000
UPLOAD_DIR = ROOT / "uploads"
IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
TS_FMT = "%Y-%m-%d"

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
    """Smart App Control state: off | evaluation | enforcement | unknown."""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SYSTEM\CurrentControlSet\Control\CI\Policy",
        ) as k:
            v, _ = winreg.QueryValueEx(k, "VerifiedAndReputablePolicyState")
        return {0: "off", 1: "enforcement", 2: "evaluation"}.get(int(v), "unknown")
    except Exception:  # noqa: BLE001 - non-Windows or no permission
        return "unknown" if os.name != "nt" else "unknown"


def probe_engine(timeout: int = 60) -> dict:
    """Try importing torch+numpy+Pillow in a throwaway subprocess."""
    py = str(ROOT / ".venv" / "Scripts" / "python.exe")
    if not os.path.exists(py):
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
    h["device"] = "cpu"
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
    "mode": None,
    "total": 0,
    "done": 0,
    "current": None,      # stem being processed
    "stage": "",          # detect | segment | render | verify
    "started": 0.0,
    "finished": 0.0,
    "items": {},          # stem -> queued|analyzing|done|failed|cached
    "log": [],
    "error": "",
}
_PROC = {"p": None}


def _log(line: str) -> None:
    with _LOCK:
        _JOB["log"].append(line[-500:])
        _JOB["log"] = _JOB["log"][-60:]


def _load_captures_meta() -> dict:
    path = ROOT / "config" / "captures.json"
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


def _save_captures_meta(meta: dict) -> None:
    path = ROOT / "config" / "captures.json"
    keep = {k: v for k, v in meta.items() if not str(k).startswith("_")}
    header = {"_comment": "Capture metadata for the progress UI. date = YYYY-MM-DD; empty = file mtime. label = display name."}
    with open(path, "w", encoding="utf-8") as f:
        json.dump({**header, **keep}, f, indent=2, ensure_ascii=False)


def pending_list() -> list:
    """Staged uploads + already-analyzed outputs, newest knowledge first."""
    meta = _load_captures_meta()
    items = []
    for d in (ROOT / "sample_images", UPLOAD_DIR):
        if not d.is_dir():
            continue
        for p in sorted(d.iterdir()):
            if p.suffix.lower() not in IMG_EXTS or not p.is_file():
                continue
            stem = p.stem
            m = meta.get(stem) or {}
            done = (ROOT / "outputs" / f"{stem}_instances.json").exists()
            items.append({
                "stem": stem,
                "src": "uploads" if d == UPLOAD_DIR else "sample_images",
                "ext": p.suffix.lower(),
                "size_kb": round(p.stat().st_size / 1024, 1),
                "date": str(m.get("date") or ""),
                "label": str(m.get("label") or stem),
                "zone": str(m.get("zone") or ""),
                "storey": str(m.get("storey") or ""),
                "analyzed": done,
                "status": _JOB["items"].get(stem, "done" if done else "staged"),
            })
    items.sort(key=lambda r: (r["date"] or "9999-99-99", r["stem"]))
    return items


def _refresh_data() -> None:
    try:
        import progress_counts as PC

        PC.main()
    except Exception as exc:  # noqa: BLE001 - data refresh must not kill jobs
        _log(f"[data] refresh failed: {exc}")


def _run_pipeline(stems: list, mode: str, files: dict) -> None:
    py = str(ROOT / ".venv" / "Scripts" / "python.exe")
    if not os.path.exists(py):
        py = sys.executable
    paths = [files[s] for s in stems]
    manifest = ROOT / "outputs" / "analysis_manifest.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(paths), encoding="utf-8")
    cmd = [py, "-u", str(ROOT / "scripts" / "pipeline.py"),
           "--manifest", str(manifest), "--out", str(ROOT / "outputs"),
           "--device", "cpu", "--threads", "8"]
    if mode == "fast":
        cmd += ["--fast"]
    else:
        cmd += ["--verify"]
    _log(f"[run] {len(stems)} image(s), {mode}; models loaded once for this batch")
    try:
        proc = subprocess.Popen(
            cmd, cwd=str(ROOT), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, bufsize=1,
        )
    except Exception as exc:  # noqa: BLE001
        with _LOCK:
            _JOB.update(state="error", error=str(exc)[:300], finished=time.time())
        return
    with _LOCK:
        _PROC["p"] = proc
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip()
        if not line:
            continue
        _log(line)
        with _LOCK:
            if line.startswith("[[stage]]"):
                kv = dict(part.split("=", 1) for part in line[9:].split() if "=" in part)
                stem = kv.get("file", "").rsplit(".", 1)[0]
                if stem:
                    _JOB["current"] = stem
                    _JOB["stage"] = kv.get("step", "")
                    _JOB["items"][stem] = "analyzing"
            elif line.startswith("[[done]]"):
                kv = dict(part.split("=", 1) for part in line[8:].split() if "=" in part)
                stem = kv.get("file", "").rsplit(".", 1)[0]
                if stem and stem in _JOB["items"]:
                    _JOB["items"][stem] = "done"
                    _JOB["done"] += 1
                _refresh_data()
            elif line.startswith("[[fail]]"):
                kv = dict(part.split("=", 1) for part in line[8:].split() if "=" in part)
                stem = kv.get("file", "").rsplit(".", 1)[0]
                if stem and stem in _JOB["items"]:
                    _JOB["items"][stem] = "failed"
                    _JOB["done"] += 1
    proc.wait()
    with _LOCK:
        _PROC["p"] = None
        if _JOB["state"] == "running":
            failed = [s for s, st in _JOB["items"].items() if st == "failed"]
            _JOB.update(state="done" if not failed else "error",
                        finished=time.time(), current=None, stage="",
                        error="" if not failed else f"{len(failed)} file(s) failed")
        _refresh_data()



# ---------------------------------------------------------------------------
# HTTP layer

class Handler(http.server.SimpleHTTPRequestHandler):
    server_version = "SiteProgress/1.0"

    def log_message(self, *a):  # quiet; job log carries the signal
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _body(self, limit_mb=200):
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > limit_mb * 1024 * 1024:
            return None
        return self.rfile.read(n)

    def do_GET(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        if u.path == "/api/health":
            return self._json(health(refresh="refresh" in (u.query or "")))
        if u.path == "/api/job":
            with _LOCK:
                snap = dict(_JOB)
                snap["elapsed"] = round(time.time() - snap["started"], 1) if snap["started"] else 0.0
            return self._json(snap)
        if u.path == "/api/pending":
            return self._json({"items": pending_list(), "job": _JOB["state"]})
        if u.path == "/":
            self.send_response(302)
            self.send_header("Location", "/ui/")
            self.end_headers()
            return
        return super().do_GET()


    def do_POST(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        if u.path == "/api/upload":
            qs = urllib.parse.parse_qs(u.query or "")
            name = (qs.get("name") or ["upload.jpg"])[0]
            stem = Path(name).stem[:80] or "upload"
            stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem)
            ext = Path(name).suffix.lower() or ".jpg"
            if ext not in IMG_EXTS:
                return self._json({"error": f"unsupported type {ext}"}, 400)
            UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
            cand, k = stem, 1
            while (UPLOAD_DIR / f"{cand}{ext}").exists():
                k += 1
                cand = f"{stem}-{k}"
            stem = cand
            raw = self._body()
            if raw is None:
                return self._json({"error": "empty or oversize body"}, 400)
            (UPLOAD_DIR / f"{stem}{ext}").write_bytes(raw)
            date = (qs.get("date") or [""])[0].strip()
            label = (qs.get("label") or [""])[0].strip()
            if not date or not label:
                gd, gl = guess_date_label(name)
                date = date or gd
                label = label or gl
            meta = _load_captures_meta()
            if stem not in meta:
                meta[stem] = {"date": date, "label": label, "zone": "", "storey": ""}
            else:
                if date:
                    meta[stem]["date"] = date
                if label:
                    meta[stem]["label"] = label
            _save_captures_meta(meta)
            with _LOCK:
                _JOB["items"].setdefault(stem, "staged")
            return self._json({"stem": stem, "date": date, "label": label,
                               "size_kb": round(len(raw) / 1024, 1)})


        if u.path == "/api/remove":
            raw = self._body(limit_mb=1) or b"{}"
            try:
                stem = json.loads(raw.decode("utf-8")).get("stem", "")
            except (ValueError, AttributeError):
                stem = ""
            found = next((UPLOAD_DIR / f"{stem}{e}" for e in IMG_EXTS
                          if (UPLOAD_DIR / f"{stem}{e}").exists()), None)
            if found:
                found.unlink()
            with _LOCK:
                _JOB["items"].pop(stem, None)
            return self._json({"removed": stem, "found": bool(found)})

        if u.path == "/api/analyze":
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            mode = str(body.get("mode") or "thorough")
            if mode not in ("thorough", "fast"):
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
                items = {i["stem"]: i for i in pending_list()}
                wanted = [str(s) for s in (body.get("stems") or []) if str(s) in items]
                if not wanted:
                    wanted = [i["stem"] for i in pending_list()
                              if i["status"] in ("staged", "failed")]
                if not wanted:
                    return self._json({"error": "nothing to analyze"}, 400)
                files = {}
                for s in wanted:
                    it = items[s]
                    base = UPLOAD_DIR if it["src"] == "uploads" else ROOT / "sample_images"
                    files[s] = str(base / f"{s}{it['ext']}")
                _JOB.update(state="running", mode=mode, total=len(wanted), done=0,
                            current=None, stage="queued", started=time.time(),
                            finished=0.0, items={s: "queued" for s in wanted},
                            log=[], error="")
            t = threading.Thread(target=_run_pipeline,
                                 args=(wanted, mode, files), daemon=True)
            t.start()
            return self._json({"job": "started", "total": len(wanted), "mode": mode})

        if u.path == "/api/cancel":
            with _LOCK:
                p = _PROC.get("p")
                if p and _JOB["state"] == "running":
                    try:
                        p.terminate()
                    except Exception:  # noqa: BLE001
                        pass
                    _JOB.update(state="cancelled", finished=time.time(),
                                current=None, stage="")
                    return self._json({"job": "cancelled"})
            return self._json({"job": "not-running"})

        return self._json({"error": f"unknown route {u.path}"}, 404)


def main() -> int:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    _refresh_data()
    threading.Thread(target=lambda: health(refresh=True), daemon=True).start()
    handler = functools.partial(Handler, directory=str(ROOT))
    socketserver.TCPServer.allow_reuse_address = True
    with socketserver.TCPServer(("127.0.0.1", PORT), handler) as httpd:
        print(f"serving {ROOT} at http://localhost:{PORT}/ui/")
        try:
            webbrowser.open(f"http://localhost:{PORT}/ui/")
        except Exception:  # noqa: BLE001 - headless is fine
            pass
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
