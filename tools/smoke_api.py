"""End-to-end API smoke test for the Site Progress app (stdlib only).

Starts tools/app_server.py on a spare port, exercises every route the UI
uses, runs one real free-text search through Grounding DINO + SAM2, and
reports pass/fail per check. Exits non-zero if anything fails.

Run:
  .venv\\Scripts\\python.exe tools\\smoke_api.py
  .venv\\Scripts\\python.exe tools\\smoke_api.py --no-search   (skip the slow model leg)
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)

RESULTS: list[tuple[bool, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((bool(ok), name, detail))
    print(("  PASS  " if ok else "  FAIL  ") + name + (f"   [{detail}]" if detail else ""))
    return bool(ok)


def request(base: str, method: str, path: str, body=None, timeout: int = 300):
    data = None
    headers = {}
    if body is not None:
        if isinstance(body, (dict, list)):
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif isinstance(body, bytes):
            data = body
        else:
            data = str(body).encode("utf-8")
    req = urllib.request.Request(base + path, data=data, headers=headers, method=method)
    ctx = None
    if base.startswith("https://"):
        import ssl
        ctx = ssl._create_unverified_context()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
            return resp.status, resp.read(), dict(resp.headers)
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(), dict(exc.headers or {})
    except Exception as exc:  # noqa: BLE001 - report transport failures as a status
        return 0, str(exc).encode("utf-8"), {}


def jrequest(base: str, method: str, path: str, body=None, timeout: int = 300):
    code, raw, headers = request(base, method, path, body, timeout)
    try:
        return code, json.loads(raw.decode("utf-8", "replace")), headers
    except Exception:  # noqa: BLE001
        return code, {"_raw": raw[:400].decode("utf-8", "replace")}, headers


def wait_ready(base: str, timeout: float = 40.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        code, _, _ = request(base, "GET", "/api/job", timeout=5)
        if code == 200:
            return True
        time.sleep(0.5)
    return False

def poll_job(base: str, timeout: float) -> bool:
    """Wait for the singleton job to leave 'running'. True only on success."""
    deadline = time.time() + timeout
    last = ""
    while time.time() < deadline:
        code, body, _ = jrequest(base, "GET", "/api/job", timeout=30)
        state = str(body.get("state"))
        last = f"{state} done={body.get('done')}/{body.get('total')} err={body.get('error')}"
        if state == "done":
            return True
        if state in ("failed", "error"):
            print(f"        job failed: {last}")
            return False
        time.sleep(3)
    print(f"        job timed out: {last}")
    return False


def bail(msg: str) -> int:
    check(msg, False)
    return report()


def report() -> int:
    failed = [r for r in RESULTS if not r[0]]
    print("")
    print(f"SMOKE: {len(RESULTS) - len(failed)}/{len(RESULTS)} passed")
    for ok, name, detail in RESULTS:
        if not ok:
            print(f"  FAILED: {name}  [{detail}]")
    return 1 if failed else 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-search", action="store_true", help="skip the slow model leg")
    ap.add_argument("--port", type=int, default=8137)
    ap.add_argument("--no-ssl", "--http", action="store_true", dest="no_ssl", help="run smoke tests over plain HTTP")
    ap.add_argument("--ssl", "--https", action="store_true", dest="ssl", help="explicitly test HTTPS (default)")
    args = ap.parse_args()

    port = args.port
    use_ssl = not args.no_ssl
    scheme = "https" if use_ssl else "http"
    base = f"{scheme}://127.0.0.1:{port}"
    srv_err = ROOT / "tools" / "_smoke_server_err.log"
    srv_cmd = [
        str(PY), str(ROOT / "tools" / "app_server.py"), "--port", str(port),
        "--no-browser",
        # The server probes hardware on startup; these checks test the HTTP
        # surface, so opt out of the GPU gate and keep the output quiet.
        "--allow-cpu", "--quiet-preflight",
    ]
    if args.no_ssl:
        srv_cmd.append("--no-ssl")
    srv = subprocess.Popen(
        srv_cmd,
        cwd=str(ROOT), stdout=subprocess.DEVNULL,
        stderr=open(srv_err, "w", encoding="utf-8"))
    try:
        if not wait_ready(base, 240):
            tail = ""
            try:
                tail = srv_err.read_text(encoding="utf-8", errors="replace")[-800:]
            except OSError:
                pass
            return bail(f"server not ready on {port}; stderr tail: {tail}")

        # -- static + core GET routes -------------------------------------
        code, body, _ = jrequest(base, "GET", "/api/job")
        check("GET /api/job", code == 200 and body.get("state") in ("idle", "done", "failed", "error", "running"),
              f"code={code} state={body.get('state')}")
        code, body, _ = request(base, "GET", "/api/health")
        check("GET /api/health", code == 200 and b"ok" in body.lower(), f"code={code}")
        code, body, hdrs = request(base, "GET", "/ui/")
        check("GET /ui/ serves html", code == 200 and b"nlSearchForm" in body, f"code={code}")
        code, body, _ = request(base, "GET", "/ui/app.js")
        check("GET /ui/app.js + wireSearch", code == 200 and b"wireSearch" in body, f"code={code}")
        code, body, _ = jrequest(base, "GET", "/api/nope")
        check("unknown API route is JSON 404", code == 404 and "error" in body, f"code={code}")

        code, body, _ = jrequest(base, "GET", "/api/projects")
        projs = [p.get("id") for p in body.get("projects", [])]
        check("GET /api/projects lists demo-site-a", code == 200 and "demo-site-a" in projs, str(projs))
        code, body, _ = jrequest(base, "GET", "/api/projects/demo-site-a")
        caps = body.get("captures_list") or []
        check("GET /api/projects/demo-site-a has captures", code == 200 and len(caps) > 0,
              f"n_captures={body.get('n_captures')}")

        # -- project lifecycle --------------------------------------------
        code, body, _ = jrequest(base, "POST", "/api/project",
                                 {"name": "__smoke site", "description": "temp smoke project"})
        pid = body.get("id")
        check("POST /api/project", code == 200 and bool(pid), f"code={code} id={pid}")
        if not pid:
            return bail("cannot continue without a created project")
        code, body, _ = jrequest(base, "GET", f"/api/projects/{pid}")
        check("GET created project", code == 200 and body.get("project_id") == pid,
              f"code={code} project_id={body.get('project_id')}")

        # a corrupt upload must be rejected, not staged for a confusing failure
        code, body, _ = jrequest(base, "POST",
                                 f"/api/projects/{pid}/upload?name=garbage.jpg",
                                 body=b"\xff\xd8\xff\xe0 not really a jpeg \x00\x01")
        check("corrupt upload rejected with 400", code == 400 and "error" in body,
              f"code={code} {json.dumps(body)[:120]}")

        # -- upload (reuse a real demo photo) ------------------------------
        demo_img = ROOT / "projects" / "demo-site-a" / "uploads"
        src = next((p for p in demo_img.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")), None)
        if src is None:
            check("have a demo image to upload", False, str(demo_img))
        else:
            code, body, _ = jrequest(
                base, "POST",
                f"/api/projects/{pid}/upload?name=smoke.jpg&date=2026-09-18&label=smoke",
                body=src.read_bytes())
            upstem = body.get("stem")
            check("POST upload", code == 200 and bool(upstem), f"code={code} stem={upstem}")
            code, body, _ = jrequest(base, "PUT", f"/api/projects/{pid}/captures/{upstem}",
                                     {"label": "smoke relabel"})
            check("PUT capture meta", code == 200 and body.get("ok") is True, f"code={code}")
            code, body, _ = jrequest(base, "PUT", f"/api/projects/{pid}", {"name": "__smoke site 2"})
            check("PUT project rename", code == 200 and body.get("name") == "__smoke site 2", f"code={code}")

        # -- natural language search (the slow, real leg) -------------------
        if args.no_search:
            check("POST query (skipped by --no-search)", True)
        else:
            code, body, _ = jrequest(base, "POST", f"/api/projects/{pid}/query",
                                     {"query": "scaffolding", "fast": True})
            check("POST /api/.../query starts job", code == 200 and body.get("job") == "started",
                  f"code={code} {json.dumps(body)[:120]}")
            ok = poll_job(base, 1200)
            check("query job reaches done", ok)
            if ok:
                code, body, _ = jrequest(base, "GET",
                                         f"/api/query/results?project={pid}&q=scaffolding")
                check("GET /api/query/results", code == 200 and body.get("available") is True,
                      f"code={code} total={body.get('total')}")
                rows = body.get("images") or []
                if rows:
                    imgurl = (base + rows[0].get("image", "")) if rows[0].get("image", "").startswith("/") else rows[0].get("image", "")
                    code, raw, _ = request(base, "GET", rows[0].get("image", ""), timeout=60)
                    check("annotated result image downloadable", code == 200 and len(raw) > 1000,
                          f"code={code} bytes={len(raw)}")

        # -- teardown -------------------------------------------------------
        code, body, _ = jrequest(base, "DELETE", f"/api/projects/{pid}")
        check("DELETE project", code == 200 and body.get("deleted") == pid, f"code={code}")
        code, body, _ = jrequest(base, "GET", f"/api/projects/{pid}")
        check("deleted project now 404", code == 404, f"code={code}")

        return report()
    finally:
        srv.terminate()
        try:
            srv.wait(timeout=10)
        except Exception:  # noqa: BLE001
            srv.kill()


if __name__ == "__main__":
    sys.exit(main())
