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

sys.path.insert(0, str(ROOT / "scripts"))
import projects_store as PS  # noqa: E402  (scripts/ on the path above)


def _ctx(project_id: str | None):
    """Resolve active storage: a project dir, or the legacy root layout.

    Every route is written against this context so the same code serves
    both. Home-page projects are the primary path; the legacy root keeps
    working so today's data never breaks.
    """
    if project_id:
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
        "url_base": "..",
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


def _load_captures_meta(ctx) -> dict:
    try:
        with open(ctx["captures"], "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (FileNotFoundError, json.JSONDecodeError):
        return {}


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
            items.append({
                "stem": stem,
                "src": "uploads" if d == ctx["uploads"] else "sample_images",
                "ext": p.suffix.lower(),
                "size_kb": round(p.stat().st_size / 1024, 1),
                "date": str(m.get("date") or ""),
                "label": str(m.get("label") or stem),
                "zone": str(m.get("zone") or ""),
                "storey": str(m.get("storey") or ""),
                "thumb": f"{ctx['url_base']}/{'uploads' if d == ctx['uploads'] else 'sample_images'}/{p.name}",
                "analyzed": done,
                "status": _JOB["items"].get(stem, "done" if done else "staged"),
            })
    items.sort(key=lambda r: (r["date"] or "9999-99-99", r["stem"]))
    return items


def _refresh_data(ctx) -> None:
    try:
        import progress_counts as PC

        PC.main(ctx["dir"] if ctx["id"] else None)
    except Exception as exc:  # noqa: BLE001 - data refresh must not kill jobs
        _log(f"[data] refresh failed: {exc}")


def _run_pipeline(ctx, stems: list, mode: str, files: dict) -> None:
    py = str(ROOT / ".venv" / "Scripts" / "python.exe")
    if not os.path.exists(py):
        py = sys.executable
    paths = [files[s] for s in stems]
    manifest = ctx["outputs"] / "_analysis_manifest.json"
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text(json.dumps(paths), encoding="utf-8")
    cmd = [py, "-u", str(ROOT / "scripts" / "pipeline.py"),
           "--manifest", str(manifest), "--out", str(ctx["outputs"]),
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
    protocol_version = "HTTP/1.1"

    def address_string(self):
        # Cooper & Krug: Never block UI requests on reverse-DNS lookup latency
        return self.client_address[0]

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
            return self._json({"items": pending_list(_ctx(None)), "job": _JOB["state"]})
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
            try:
                with open(data, "r", encoding="utf-8") as f:
                    payload = json.load(f)
            except (FileNotFoundError, json.JSONDecodeError):
                payload = {"project": m.group(1), "n_captures": 0, "captures": [],
                           "groups": [], "group_meta": {}, "mode": "relative"}
            return self._json({**payload, "captures_list": pending_list(ctx),
                               "job": dict(_JOB)})
        m = re.fullmatch(r"/api/projects/([a-z0-9][a-z0-9-]{0,63})/(pending|job)", u.path)
        if m:
            ctx = _ctx(m.group(1))
            if not ctx:
                return self._json({"error": "no such project"}, 404)
            if m.group(2) == "pending":
                return self._json({"items": pending_list(ctx), "job": _JOB["state"]})
            with _LOCK:
                snap = dict(_JOB)
                snap["elapsed"] = round(time.time() - snap["started"], 1) if snap["started"] else 0.0
            return self._json(snap)
        if u.path == "/":
            self.send_response(302)
            self.send_header("Location", "/ui/")
            self.end_headers()
            return
        return super().do_GET()

    def do_PUT(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        m = re.fullmatch(r"/api/captures/(.+)", u.path)
        if m:
            stem = m.group(1)
            if not re.fullmatch(r"[A-Za-z0-9._-]+", stem):
                return self._json({"error": "bad stem"}, 400)
            raw = self._body()
            try:
                patch = json.loads(raw.decode("utf-8")) if raw else {}
            except (ValueError, AttributeError):
                patch = {}
            if not isinstance(patch, dict) or not patch:
                return self._json({"error": "nothing to update"}, 400)
            ctx = _ctx(None)
            with _LOCK:
                meta = _load_captures_meta(ctx)
                if stem not in meta:
                    return self._json({"error": "unknown capture"}, 404)
                for k in ("date", "label", "zone", "storey"):
                    if k in patch:
                        meta[stem][k] = str(patch[k])[:120]
                _save_captures_meta(ctx, meta)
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
            res = PS.update_project(pid, name, desc)
            if res:
                return self._json(res)
            return self._json({"error": "project not found"}, 404)
        return self._json({"error": "not found"}, 404)

    def do_DELETE(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        m = re.fullmatch(r"/api/projects/(.+)", u.path)
        if m:
            pid = m.group(1)
            if PS.delete_project(pid):
                return self._json({"deleted": pid})
            return self._json({"error": "not found"}, 404)
        return self._json({"error": "not found"}, 404)

    def do_POST(self):  # noqa: N802
        u = urllib.parse.urlsplit(self.path)
        if u.path == "/api/project":
            raw = self._body(limit_mb=1) or b"{}"
            try:
                body = json.loads(raw.decode("utf-8"))
            except (ValueError, AttributeError):
                body = {}
            name = (body.get("name") or "Project").strip() or "Project"
            desc = (body.get("description") or "").strip()[:300]
            meta = PS.create_project(name, desc)
            return self._json(meta)
        # Match /api/upload or /api/projects/:id/upload
        m_up = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?upload", u.path)
        if m_up:
            proj_id = m_up.group(1)
            ctx = _ctx(proj_id) or _ctx(None)
            target_upload_dir = ctx["uploads"]
            qs = urllib.parse.parse_qs(u.query or "")
            if not proj_id:
                proj_id = (qs.get("project") or [None])[0]
                ctx = _ctx(proj_id) or _ctx(None)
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
            (target_upload_dir / f"{stem}{ext}").write_bytes(raw)
            date = (qs.get("date") or [""])[0].strip()
            label = (qs.get("label") or [""])[0].strip()
            if not date or not label:
                gd, gl = guess_date_label(name)
                date = date or gd
                label = label or gl
            meta = _load_captures_meta(ctx)
            if stem not in meta:
                meta[stem] = {"date": date, "label": label, "zone": "", "storey": ""}
            else:
                if date:
                    meta[stem]["date"] = date
                if label:
                    meta[stem]["label"] = label
            _save_captures_meta(ctx, meta)
            with _LOCK:
                _JOB["items"].setdefault(stem, "staged")
            return self._json({"stem": stem, "date": date, "label": label,
                               "size_kb": round(len(raw) / 1024, 1),
                               "project": ctx["id"]})

        m_rm = re.fullmatch(r"/api/(?:projects/([a-z0-9][a-z0-9-]{0,63})/)?remove", u.path)
        if m_rm:
            proj_id = m_rm.group(1)
            ctx = _ctx(proj_id) or _ctx(None)
            raw = self._body(limit_mb=1) or b"{}"
            try:
                stem = json.loads(raw.decode("utf-8")).get("stem", "")
            except (ValueError, AttributeError):
                stem = ""
            found = next((ctx["uploads"] / f"{stem}{e}" for e in IMG_EXTS
                          if (ctx["uploads"] / f"{stem}{e}").exists()), None)
            if found:
                found.unlink()
            with _LOCK:
                _JOB["items"].pop(stem, None)
            return self._json({"removed": stem, "found": bool(found)})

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
            ctx = _ctx(proj_id) or _ctx(None)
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
                _JOB.update(state="running", mode=mode, total=len(wanted), done=0,
                            current=None, stage="queued", started=time.time(),
                            finished=0.0, items={s: "queued" for s in wanted},
                            log=[], error="")
            t = threading.Thread(target=_run_pipeline,
                                 args=(ctx, wanted, mode, files), daemon=True)
            t.start()
            return self._json({"job": "started", "total": len(wanted), "mode": mode, "project": ctx["id"]})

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


class ThreadingServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, server_address, RequestHandlerClass):
        import socket
        try:
            self.address_family = socket.AF_INET6
            super().__init__(("", server_address[1]), RequestHandlerClass)
            # Enable dual-stack: accepts both IPv4 (127.0.0.1) and IPv6 (::1 / localhost) instantly
            try:
                self.socket.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            except (AttributeError, OSError):
                pass
        except OSError:
            self.address_family = socket.AF_INET
            super().__init__(("0.0.0.0", server_address[1]), RequestHandlerClass)

def main() -> int:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    _refresh_data(_ctx(None))
    threading.Thread(target=lambda: health(refresh=True), daemon=True).start()
    handler = functools.partial(Handler, directory=str(ROOT))
    with ThreadingServer(("", PORT), handler) as httpd:
        print(f"serving {ROOT} at http://127.0.0.1:{PORT}/ui/")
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
