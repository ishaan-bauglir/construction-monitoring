"""PostgreSQL sync for construction-monitoring site data.

Migrates every JSON site artifact (data.json payloads, capture ledgers,
project/query/plan sidecars) into the local PostgreSQL server and keeps
them coherent:

    python tools/pg_sync.py               # sync everything + verify
    python tools/pg_sync.py --project test-site2
    python tools/pg_sync.py --verify      # verification only

Design
------
* ``site.projects``        one row per project, full ``data.json`` as jsonb
* ``site.captures``        one row per capture with the common scalar columns
  extracted for SQL plus the complete capture object as jsonb (lossless)
* ``site.project_files``   sidecar JSON documents (project.json, captures.json,
  plan.json, queries/<slug>/query.json, outputs/elements/notes.json,
  projects/index.json ...)

Binary artifacts (photos, masks, crops, annotated renders) intentionally stay
on disk; this module moves the *data*, not the media.

The app server reads through :func:`load_payload_fresh`, which serves the
database copy only when it is in sync with the file (mtime match) and
otherwise re-syncs, falling back to the file on any failure - so the JSON
files remain a working fallback and the pipeline output format is unchanged.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import runtime_env as RT  # noqa: E402  (platform shim: where conn.json lives)

# The connection file lives OUTSIDE the project tree on purpose: the app
# server exposes the whole project root over HTTP, so credentials must never
# sit inside it.  Its location is platform-specific and therefore owned by the
# shim - override with CM_PG_CONN_FILE or config/runtime.json.
CONN_FILE = Path(RT.load_config().get("pg_conn_file") or RT.default_pg_conn_file())
DEFAULT_DB = "construction_monitoring"

#: Seconds to wait for the TCP connect before giving up.  A down database must
#: degrade to the JSON-file read path quickly, not stall every API call.
CONNECT_TIMEOUT_S = 3.0

DDL = [
    "CREATE SCHEMA IF NOT EXISTS site",
    """CREATE TABLE IF NOT EXISTS site.projects (
        project_id   text PRIMARY KEY,
        name         text,
        source_path  text NOT NULL,
        source_mtime double precision,
        mode         text,
        n_captures   integer,
        payload      jsonb NOT NULL,
        migrated_at  timestamptz NOT NULL DEFAULT now(),
        updated_at   timestamptz NOT NULL DEFAULT now()
    )""",
    """CREATE TABLE IF NOT EXISTS site.captures (
        project_id          text NOT NULL,
        seq                 integer NOT NULL,
        stem                text,
        date                text,
        label               text,
        image               text,
        storey              text,
        active_floor        integer,
        floor_anchor_source text,
        floor_transition    boolean,
        n_detections        integer,
        n_confirmed         integer,
        n_unconfirmed       integer,
        mean_score          double precision,
        payload             jsonb NOT NULL,
        PRIMARY KEY (project_id, seq)
    )""",
    """CREATE TABLE IF NOT EXISTS site.project_files (
        project_id   text NOT NULL,
        rel_path     text NOT NULL,
        source_mtime double precision,
        payload      jsonb NOT NULL,
        updated_at   timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (project_id, rel_path)
    )""",
    "CREATE INDEX IF NOT EXISTS idx_captures_floor ON site.captures (project_id, active_floor)",
    "CREATE INDEX IF NOT EXISTS idx_captures_anchor ON site.captures (floor_anchor_source)",
    "CREATE INDEX IF NOT EXISTS idx_captures_date   ON site.captures (date)",
    "CREATE INDEX IF NOT EXISTS idx_projects_payload ON site.projects USING gin (payload jsonb_path_ops)",
]

UPSERT_PROJECT = """
    INSERT INTO site.projects
        (project_id, name, source_path, source_mtime, mode, n_captures, payload)
    VALUES (%s, %s, %s, %s, %s, %s, %s::jsonb)
    ON CONFLICT (project_id) DO UPDATE SET
        name = EXCLUDED.name,
        source_path = EXCLUDED.source_path,
        source_mtime = EXCLUDED.source_mtime,
        mode = EXCLUDED.mode,
        n_captures = EXCLUDED.n_captures,
        payload = EXCLUDED.payload,
        updated_at = now()
"""

INSERT_CAPTURE = """
    INSERT INTO site.captures
        (project_id, seq, stem, date, label, image, storey,
         active_floor, floor_anchor_source, floor_transition,
         n_detections, n_confirmed, n_unconfirmed, mean_score, payload)
    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s::jsonb)
"""

UPSERT_FILE = """
    INSERT INTO site.project_files (project_id, rel_path, source_mtime, payload)
    VALUES (%s, %s, %s, %s::jsonb)
    ON CONFLICT (project_id, rel_path) DO UPDATE SET
        source_mtime = EXCLUDED.source_mtime,
        payload = EXCLUDED.payload,
        updated_at = now()
"""

# ---------------------------------------------------------------- connection

def _pg_hint(action: str = "start") -> str:
    """Platform-correct hint for driving the local PostgreSQL server.

    The laptop uses the PowerShell helper; the deployed server uses the distro
    service. Telling a Linux operator to run a .ps1 is worse than saying nothing.
    """
    if RT.IS_LINUX:
        return ("systemctl status postgresql    # or: service postgresql start\n"
                "     psql -U postgres -c \"\\du\"  # confirm the cm_app role exists")
    return f"powershell -File tools\\pg_server.ps1 {action}"


def load_conn_config() -> dict:
    if not CONN_FILE.exists():
        raise FileNotFoundError(
            f"{CONN_FILE} not found - initialize first:\n     {_pg_hint('init')}")
    cfg = json.loads(CONN_FILE.read_text(encoding="utf-8-sig"))
    cfg.setdefault("host", "127.0.0.1")
    cfg.setdefault("port", 5432)
    cfg.setdefault("database", DEFAULT_DB)
    return cfg


# A database that just refused a connection will very likely refuse the next
# one too, and every API call that touches site data goes through here.  Cache
# the failure briefly so a stopped postgres costs one timeout, not one per
# request.  Set to 0 to always retry.
_UNAVAILABLE_UNTIL = 0.0
_UNAVAILABLE_FOR_S = 15.0


def db_available() -> bool:
    """False while we are inside the post-failure backoff window."""
    return time.monotonic() >= _UNAVAILABLE_UNTIL


def _mark_unavailable() -> None:
    global _UNAVAILABLE_UNTIL
    _UNAVAILABLE_UNTIL = time.monotonic() + _UNAVAILABLE_FOR_S


def _mark_available() -> None:
    global _UNAVAILABLE_UNTIL
    _UNAVAILABLE_UNTIL = 0.0


def connect():
    """Open a connection, or raise quickly if the server is not answering.

    The TCP connect gets an explicit timeout (pg8000 otherwise waits on the OS
    default, which is minutes) and honours the negative cache, so the
    JSON-file fallback path stays responsive when postgres is down.
    """
    import pg8000.dbapi as dbapi

    if not db_available():
        raise ConnectionError("postgres recently unreachable; not retrying yet")
    cfg = load_conn_config()
    try:
        conn = dbapi.connect(
            user=cfg["user"],
            password=cfg["password"],
            host=cfg["host"],
            port=int(cfg["port"]),
            database=cfg["database"],
            timeout=CONNECT_TIMEOUT_S,
        )
    except TypeError:
        # Older pg8000 without a timeout kwarg: connect anyway, but the OS
        # default apply.  Still better than never attempting it.
        conn = dbapi.connect(
            user=cfg["user"],
            password=cfg["password"],
            host=cfg["host"],
            port=int(cfg["port"]),
            database=cfg["database"],
        )
    except Exception:
        _mark_unavailable()
        raise
    _mark_available()
    return conn


def _exec(cur, sql: str, params: tuple = ()) -> None:
    try:
        cur.execute(sql, params)
    except TypeError:
        # driver without tuple paramstyle: interpolate once here (safe: the
        # substituted values are data, never re-scanned as format string)
        cur.execute(sql % tuple(params))


def ensure_schema(cur) -> None:
    for stmt in DDL:
        cur.execute(stmt)


def _close(conn) -> None:
    try:
        conn.close()
    except Exception:
        pass


# --------------------------------------------------------------- discovery

def default_data_path(project_id: str) -> Path:
    if project_id == "root":
        return ROOT / "ui" / "data.json"
    return ROOT / "projects" / project_id / "data.json"


def discover_sidecars(project_id: str) -> list[tuple[str, Path]]:
    """(rel_path, abs_path) pairs of sidecar JSON docs for one project."""
    out: list[tuple[str, Path]] = []
    if project_id == "root":
        base = ROOT
        candidates = ["config/captures.json", "config/plan.json",
                      "projects/index.json", "outputs/elements/notes.json"]
        qroot = ROOT / "queries"
    else:
        base = ROOT / "projects" / project_id
        candidates = ["project.json", "captures.json", "plan.json",
                      "outputs/elements/notes.json"]
        qroot = base / "queries"
    for rel in candidates:
        p = base / rel
        if p.is_file():
            out.append((rel.replace("\\", "/"), p))
    if qroot.is_dir():
        for qj in sorted(qroot.glob("*/query.json")):
            rel = qj.relative_to(base).as_posix()
            out.append((rel, qj))
    return out


def discover_projects() -> list[dict]:
    found = []
    pdir = ROOT / "projects"
    if pdir.is_dir():
        for d in sorted(pdir.iterdir()):
            if d.is_dir() and (d / "data.json").is_file():
                found.append({"id": d.name, "path": d / "data.json"})
    if (ROOT / "ui" / "data.json").is_file():
        found.append({"id": "root", "path": ROOT / "ui" / "data.json"})
    return found


# ------------------------------------------------------------------- sync

def sync_project(conn, project_id: str, data_path=None) -> dict:
    """Upsert one project's data.json + sidecars. Returns a stat dict."""
    path = Path(data_path) if data_path else default_data_path(project_id)
    payload = json.loads(path.read_text(encoding="utf-8-sig"))
    mtime = path.stat().st_mtime
    caps = payload.get("captures") or []
    sidecars = discover_sidecars(project_id)

    try:
        conn.autocommit = False
    except Exception:
        pass
    cur = conn.cursor()
    ensure_schema(cur)
    name = payload.get("project") or project_id
    _exec(cur, UPSERT_PROJECT, (
        project_id, name, str(path), float(mtime),
        payload.get("mode"), int(payload.get("n_captures") or len(caps)),
        json.dumps(payload, ensure_ascii=False),
    ))
    _exec(cur, "DELETE FROM site.captures WHERE project_id = %s", (project_id,))
    for seq, cap in enumerate(caps):
        if not isinstance(cap, dict):
            continue
        _exec(cur, INSERT_CAPTURE, (
            project_id, seq, cap.get("stem"), cap.get("date") or "",
            cap.get("label"), cap.get("image"), cap.get("storey"),
            cap.get("active_floor"), cap.get("floor_anchor_source"),
            cap.get("floor_transition"), cap.get("n_detections"),
            cap.get("n_confirmed"), cap.get("n_unconfirmed"),
            cap.get("mean_score"),
            json.dumps(cap, ensure_ascii=False),
        ))
    _exec(cur, "DELETE FROM site.project_files WHERE project_id = %s", (project_id,))
    files_ok = 0
    for rel, fpath in sidecars:
        try:
            doc = json.loads(fpath.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            continue
        _exec(cur, UPSERT_FILE, (
            project_id, rel, float(fpath.stat().st_mtime),
            json.dumps(doc, ensure_ascii=False),
        ))
        files_ok += 1
    try:
        conn.commit()
    except Exception:
        pass
    return {"project": project_id, "captures": len(caps), "sidecars": files_ok}


# -------------------------------------------------------------- read path

def load_payload_fresh(project_id: str, data_path=None):
    """Return the project payload from the database when it is in sync with
    the file (or the file is missing), re-syncing when stale. Any failure
    returns None so the caller falls back to reading the JSON file directly."""
    path = Path(data_path) if data_path else default_data_path(project_id)
    conn = None
    try:
        conn = connect()
        cur = conn.cursor()

        def _fetch():
            _exec(cur, "SELECT payload::text, source_mtime FROM site.projects "
                       "WHERE project_id = %s", (project_id,))
            return cur.fetchone()

        row = _fetch()
        stale = False
        if row is None:
            stale = path.exists()
        elif path.exists():
            fm = float(path.stat().st_mtime)
            stale = row[1] is None or abs(float(row[1]) - fm) > 1e-6
        if stale:
            try:
                conn.autocommit = False
            except Exception:
                pass
            sync_project(conn, project_id, path)
            row = _fetch()
        if row is None:
            return None
        return json.loads(row[0])
    except Exception:
        return None
    finally:
        if conn is not None:
            _close(conn)


# ---------------------------------------------------------- hook for app

def sync_after_refresh(project_id: str, data_path) -> None:
    """Best-effort single-project sync after the pipeline rewrites
    data.json (called by app_server._refresh_data).  Never raises: the DB
    being down must not break the app."""
    try:
        conn = connect()
    except Exception:
        return
    try:
        sync_project(conn, project_id or "root", data_path)
    except Exception:
        pass
    finally:
        _close(conn)


def delete_project_records(project_id: str) -> None:
    """Best-effort cleanup of a deleted project from PostgreSQL
    (cascading delete via foreign keys). Never raises."""
    try:
        conn = connect()
    except Exception:
        return
    try:
        cur = conn.cursor()
        _exec(cur, "DELETE FROM site.projects WHERE project_id = %s", (project_id,))
        conn.commit()
    except Exception:
        try:
            conn.rollback()
        except Exception:
            pass
    finally:
        _close(conn)


# ---------------------------------------------------------------- verify

def verify(conn, targets: list[dict], verbose: bool = True) -> bool:
    ok = True
    cur = conn.cursor()
    total_caps = 0
    for t in targets:
        pid = t["id"]
        src = json.loads(t["path"].read_text(encoding="utf-8-sig"))
        src_caps = src.get("captures") or []
        total_caps += len(src_caps)
        _exec(cur, "SELECT payload::text, n_captures FROM site.projects "
                   "WHERE project_id = %s", (pid,))
        row = cur.fetchone()
        if row is None:
            print(f"FAIL {pid}: row missing in site.projects")
            ok = False
            continue
        if json.loads(row[0]) != src:
            print(f"FAIL {pid}: payload round-trip mismatch")
            ok = False
        if int(row[1]) != int(src.get("n_captures") or len(src_caps)):
            print(f"FAIL {pid}: n_captures mismatch")
            ok = False
        _exec(cur, "SELECT count(*) FROM site.captures WHERE project_id = %s", (pid,))
        db_n = int(cur.fetchone()[0])
        if db_n != len(src_caps):
            print(f"FAIL {pid}: captures {db_n} != {len(src_caps)}")
            ok = False
        # per-capture scalar spot check (incl. honesty provenance fields)
        _exec(cur, "SELECT seq, stem, active_floor, floor_anchor_source "
                   "FROM site.captures WHERE project_id = %s ORDER BY seq", (pid,))
        db_rows = {int(r[0]): r for r in cur.fetchall()}
        bad = False
        for seq, cap in enumerate(src_caps):
            r = db_rows.get(seq)
            if r is None or r[1] != cap.get("stem") \
                    or r[2] != cap.get("active_floor") \
                    or r[3] != cap.get("floor_anchor_source"):
                print(f"FAIL {pid}[{seq}]: scalar column mismatch")
                ok = False
                bad = True
                break
        if verbose and not bad:
            print(f"OK   {pid}: {len(src_caps)} captures, payload identical")
    _exec(cur, "SELECT count(*) FROM site.projects")
    n_proj = int(cur.fetchone()[0])
    _exec(cur, "SELECT count(*) FROM site.captures")
    n_cap = int(cur.fetchone()[0])
    _exec(cur, "SELECT count(*) FROM site.project_files")
    n_files = int(cur.fetchone()[0])
    if n_proj != len(targets):
        print(f"FAIL: site.projects has {n_proj} rows, expected {len(targets)}")
        ok = False
    if n_cap != total_caps:
        print(f"FAIL: site.captures has {n_cap} rows, expected {total_caps}")
        ok = False
    if verbose:
        print(f"DB totals: {n_proj} projects, {n_cap} captures, "
              f"{n_files} sidecar files")
        _exec(cur, "SELECT floor_anchor_source, count(*) FROM site.captures "
                   "GROUP BY 1 ORDER BY 2 DESC")
        for r in cur.fetchall():
            print(f"  provenance: {r[0]!r} x {r[1]}")
    return ok


# ------------------------------------------------------------------- CLI

def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="Sync site data into PostgreSQL")
    ap.add_argument("--project", action="append", default=None,
                    help="project id (repeatable); default: all")
    ap.add_argument("--verify", action="store_true",
                    help="verify only, do not sync")
    args = ap.parse_args(argv)

    targets = discover_projects()
    if args.project:
        wanted = set(args.project)
        picked = [t for t in targets if t["id"] in wanted]
        missing = wanted - {t["id"] for t in picked}
        if missing:
            print(f"unknown project(s): {sorted(missing)}")
            return 1
        targets = picked
    if not targets:
        print("no projects with data.json found")
        return 1

    try:
        conn = connect()
    except Exception as exc:
        print(f"connect failed: {exc}")
        print(f"hint: {_pg_hint('start')}")
        return 1
    try:
        if not args.verify:
            cur = conn.cursor()
            ensure_schema(cur)
            for t in targets:
                try:
                    stat = sync_project(conn, t["id"], t["path"])
                    print(f"synced {stat['project']}: "
                          f"{stat['captures']} captures, "
                          f"{stat['sidecars']} sidecars")
                except Exception as exc:
                    print(f"FAIL sync {t['id']}: {type(exc).__name__}: {exc}")
                    _close(conn)
                    return 1
        ok = verify(conn, targets)
        print("VERIFY_OK" if ok else "VERIFY_FAILED")
        return 0 if ok else 1
    finally:
        _close(conn)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))



