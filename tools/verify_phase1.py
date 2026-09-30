"""Phase 1 verification: shim behaviour + server boot + API parity.

Writes a human-readable report to verify_phase1.txt so the result survives a
terminal whose output cannot be read reliably.

Run:
    .venv\\Scripts\\python.exe tools\\verify_phase1.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "verify_phase1.txt"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools"))

LINES: list[str] = []
FAILS: list[str] = []


def say(msg: str = "") -> None:
    LINES.append(msg)


def check(name: str, ok: bool, detail: str = "") -> bool:
    ok = bool(ok)
    say(("  PASS  " if ok else "  FAIL  ") + name
        + (f"   [{detail}]" if detail else ""))
    if not ok:
        FAILS.append(name)
    return ok


def section(title: str) -> None:
    say("")
    say(title)
    say("-" * len(title))


def main() -> int:
    port = 8251
    base = f"http://127.0.0.1:{port}"

    section("1. runtime shim on this platform")
    import runtime_env as RT
    d = RT.describe()
    for k in ("platform", "is_windows", "venv_python", "venv_present",
              "device", "threads", "pg_conn_file", "runtime_config_present"):
        say(f"    {k:24} {d[k]}")
    check("device is cpu or cuda", d["device"] in ("cpu", "cuda"), d["device"])
    check("venv interpreter exists", d["venv_present"], d["venv_python"])
    check("python_exe() is executable", Path(RT.python_exe()).exists())
    check("pipeline_device_args() well-formed",
          RT.pipeline_device_args()[0] == "--device",
          " ".join(RT.pipeline_device_args()))
    check("sac_state() answers", isinstance(RT.sac_state(), str), RT.sac_state())
    check("health_device() reports availability",
          "device_available" in RT.health_device())
    root_s = str(ROOT).replace("\\", "/")
    check("pg conn file outside project tree",
          not str(d["pg_conn_file"]).replace("\\", "/").startswith(root_s),
          str(d["pg_conn_file"]))

    section("2. env override wins over config file")
    backup = {k: os.environ.get(k) for k in RT.OVERRIDES}
    try:
        os.environ["CM_DEVICE"] = "cuda"
        os.environ["CM_VENV"] = "no-such-venv"
        cfg = RT.load_config(reload=True)
        check("CM_DEVICE overrides config", cfg["device"] == "cuda", cfg["device"])
        check("CM_VENV overrides config", cfg["venv_dir"] == "no-such-venv")
        check("missing venv falls back to sys.executable",
              RT.python_exe() == sys.executable, RT.python_exe())
    finally:
        for k, v in backup.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        RT.load_config(reload=True)

    # Regression guard, no GPU required. preflight used to build the target
    # arch as f"sm_{cap}" from nvidia-smi's "9.0", and compare it against torch's
    # dotless "sm_90" - a mismatch that can never succeed, so every GPU was
    # reported as unsupported and no GPU deploy could pass the gate.
    section("2b. compute capability maps to torch's arch spelling")
    import preflight as PF
    hopper = {"sm_75", "sm_80", "sm_86", "sm_90", "sm_100", "sm_120"}
    for cap, want in (("9.0", "sm_90"), ("8.6", "sm_86"), ("10.0", "sm_100"),
                      ("12.0", "sm_120"), ("7.5", "sm_75")):
        got = PF.sm_name(cap)
        check(f"cap {cap} -> {want}", got == want and got in hopper, got)
    check("never emits a dotted sm_ string",
          not any("." in PF.sm_name(c) for c in ("9.0", "8.6", "10.0")))
    check("arch_name still maps 9.0 to Hopper",
          PF.arch_name("9.0") == "Hopper", PF.arch_name("9.0"))

    section("3. pg_sync failure is fast, not a hang")
    import pg_sync
    t0 = time.monotonic()
    try:
        pg_sync.connect()
        say("    (postgres is up - connect succeeded)")
        check("connect() returns promptly", time.monotonic() - t0 < 5.0,
              f"{time.monotonic() - t0:.2f}s")
    except Exception as exc:  # noqa: BLE001
        elapsed = time.monotonic() - t0
        check("connect() fails fast when postgres is down", elapsed < 6.0,
              f"{type(exc).__name__} in {elapsed:.2f}s")
    t0 = time.monotonic()
    got = pg_sync.load_payload_fresh("demo-site-a")
    check("load_payload_fresh() returns None, not a hang", got is None,
          f"{time.monotonic() - t0:.2f}s")
    t0 = time.monotonic()
    pg_sync.load_payload_fresh("demo-site-a")
    check("second call served from negative cache", time.monotonic() - t0 < 0.5,
          f"{time.monotonic() - t0:.2f}s")

    run_server_checks(port, base)

    section("summary")
    say(f"    {len(FAILS)} failure(s)" + (f": {', '.join(FAILS)}" if FAILS else ""))
    say("")
    say("VERDICT: " + ("PASS" if not FAILS else "FAIL"))
    OUT.write_text("\n".join(LINES) + "\n", encoding="utf-8")
    print("\n".join(LINES))
    return 1 if FAILS else 0


def run_server_checks(port: int, base: str) -> None:
    import runtime_env as RT
    import smoke_api as S

    section("4. server boots and serves the API")
    err_log = ROOT / "tools" / "_verify_server_err.log"
    with open(err_log, "w", encoding="utf-8") as err_f:
        srv = subprocess.Popen(
            [RT.python_exe(), str(ROOT / "tools" / "app_server.py"),
             "--port", str(port), "--no-browser",
             # The server now runs preflight on startup. These tests exercise
             # the HTTP layer, not the hardware, so opt out of the GPU gate.
             "--allow-cpu", "--quiet-preflight"],
            cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=err_f)
        try:
            if not check("server becomes ready", S.wait_ready(base, 60)):
                tail = ""
                try:
                    tail = err_log.read_text(encoding="utf-8", errors="replace")[-800:]
                except OSError:
                    pass
                say(f"        stderr tail: {tail}")
                return
            code, body, _ = S.jrequest(base, "GET", "/api/job")
            check("GET /api/job", code == 200, f"code={code}")
            code, raw, _ = S.request(base, "GET", "/api/health")
            health = json.loads(raw.decode("utf-8", "replace")) if code == 200 else {}
            check("GET /api/health", code == 200, f"code={code}")
            check("health reports a device", bool(health.get("device")),
                  str(health.get("device")))
            check("health reports device availability",
                  "device_available" in health, str(health.get("device_available")))
            code, body, _ = S.request(base, "GET", "/ui/")
            check("GET /ui/ serves html", code == 200 and b"nlSearchForm" in body)
            code, body, _ = S.jrequest(base, "GET", "/api/projects")
            ids = [p.get("id") for p in body.get("projects", [])]
            check("GET /api/projects lists demo-site-a",
                  code == 200 and "demo-site-a" in ids, str(ids))
            code, body, _ = S.jrequest(base, "GET", "/api/projects/demo-site-a")
            n_caps = len(body.get("captures_list") or [])
            check("GET /api/projects/demo-site-a has captures",
                  code == 200 and n_caps > 0, f"n={n_caps}")
            check("project payload carries project_id",
                  body.get("project_id") == "demo-site-a",
                  str(body.get("project_id")))
            lifecycle_checks(S, base)
        finally:
            srv.terminate()
            try:
                srv.wait(timeout=10)
            except Exception:  # noqa: BLE001
                srv.kill()


def lifecycle_checks(S, base: str) -> None:
    section("5. project lifecycle parity")
    code, body, _ = S.jrequest(base, "POST", "/api/project",
                               {"name": "verify-phase1-site", "description": "verify"})
    pid = body.get("id")
    if not check("POST /api/project", code == 200 and bool(pid),
                 f"code={code} id={pid}"):
        return
    code, body, _ = S.jrequest(base, "GET", f"/api/projects/{pid}")
    check("GET created project",
          code == 200 and body.get("project_id") == pid,
          f"code={code} project_id={body.get('project_id')}")
    code, body, _ = S.jrequest(
        base, "POST", f"/api/projects/{pid}/upload?name=garbage.jpg",
        body=b"\xff\xd8\xff\xe0 not a jpeg \x00\x01")
    check("corrupt upload rejected with 400", code == 400, f"code={code}")
    src = next((ROOT / "projects" / "demo-site-a" / "uploads").iterdir())
    code, body, _ = S.jrequest(
        base, "POST",
        f"/api/projects/{pid}/upload?name=v.jpg&date=2026-09-18&label=v",
        body=src.read_bytes())
    check("POST upload", code == 200 and bool(body.get("stem")),
          f"code={code} stem={body.get('stem')}")
    code, body, _ = S.jrequest(base, "PUT", f"/api/projects/{pid}/captures/v",
                               {"label": "relabelled"})
    check("PUT capture meta", code == 200 and body.get("ok") is True, f"code={code}")
    code, body, _ = S.jrequest(base, "PUT", f"/api/projects/{pid}",
                               {"name": "verify-phase1-renamed"})
    check("PUT project rename",
          code == 200 and body.get("name") == "verify-phase1-renamed", f"code={code}")
    code, body, _ = S.jrequest(base, "DELETE", f"/api/projects/{pid}")
    check("DELETE project", code == 200 and body.get("deleted") == pid, f"code={code}")
    code, _, _ = S.jrequest(base, "GET", f"/api/projects/{pid}")
    check("deleted project now 404", code == 404, f"code={code}")


if __name__ == "__main__":
    raise SystemExit(main())
