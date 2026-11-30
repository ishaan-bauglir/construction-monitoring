"""HTTP v2 API router bridging app_server.py to EnterpriseRuntime (Auth, Batching, BIM, GIS, SSE)."""

from __future__ import annotations

import json
import mimetypes
import queue
import re
import threading
import urllib.parse
from pathlib import Path
from typing import Any, Callable, Optional

from .auth import AuthenticationError, AuthorizationError
from .batch_orchestrator import QueueBackpressureError
from .runtime import EnterpriseRuntime, decode_base64_image
from .storage import PresignedURLError

_RUNTIME_LOCK = threading.Lock()
_RUNTIME: Optional[EnterpriseRuntime] = None


def get_enterprise_runtime() -> EnterpriseRuntime:
    """Thread-safe lazy singleton for EnterpriseRuntime."""
    global _RUNTIME
    with _RUNTIME_LOCK:
        if _RUNTIME is None:
            _RUNTIME = EnterpriseRuntime()
        return _RUNTIME


def shutdown_enterprise_runtime() -> None:
    """Shut down background GPU workers and render thread pools gracefully."""
    global _RUNTIME
    with _RUNTIME_LOCK:
        rt = _RUNTIME
        _RUNTIME = None
    if rt is not None:
        rt.shutdown()


def _parse_json_body(handler) -> dict:
    raw = handler._body(limit_mb=50) or b"{}"
    try:
        data = json.loads(raw.decode("utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _bearer_token(handler) -> str:
    auth_hdr = handler.headers.get("Authorization") or ""
    if auth_hdr.lower().startswith("bearer "):
        return auth_hdr[7:].strip()
    return auth_hdr.strip()


def _authorize(handler, permission: str, project_id: Optional[str] = None):
    rt = get_enterprise_runtime()
    token = _bearer_token(handler)
    return rt.auth.authorize(token, permission=permission, project_id=project_id)


def _send_sse_event(handler, event_name: str, data: dict) -> None:
    payload = f"event: {event_name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n".encode("utf-8")
    handler.wfile.write(payload)
    handler.wfile.flush()


def handle_v2_get(handler, path: str, query: str, ctx_fn: Callable[[Optional[str]], Any]) -> bool:
    """Handle GET /api/v2/... routes. Returns True if matched & handled."""
    if not path.startswith("/api/v2/"):
        return False

    rt = get_enterprise_runtime()
    qs = urllib.parse.parse_qs(query or "")

    try:
        if path == "/api/v2/auth/me":
            ctx = _authorize(handler, "project:read")
            handler._json({
                "user_id": ctx.user_id,
                "tenant_id": ctx.tenant_id,
                "role": ctx.role,
                "exp": ctx.exp,
            })
            return True

        if path == "/api/v2/orchestrator/metrics":
            _authorize(handler, "project:read")
            handler._json(rt.metrics_snapshot())
            return True

        # Presigned media serving (signature + TTL verified, no JWT header required on <img> tag)
        if path.startswith("/api/v2/storage/"):
            obj_key = urllib.parse.unquote(path[len("/api/v2/storage/"):])
            expires = int((qs.get("expires") or ["0"])[0])
            sig = (qs.get("sig") or [""])[0]
            local_path = rt.storage.verify_presigned_access(obj_key, expires, sig)
            if not local_path.is_file():
                handler._json({"error": "object not found"}, 404)
                return True
            ctype, _ = mimetypes.guess_type(str(local_path))
            handler._send_bytes(local_path.read_bytes(), ctype or "application/octet-stream")
            return True

        # Project-scoped GET endpoints
        m_proj = re.fullmatch(
            r"/api/v2/projects/([a-z0-9][a-z0-9-]{0,63})/(chainage|bim/state|gis/vector|media-url|events)",
            path,
        )
        if not m_proj:
            handler._json({"error": f"unknown v2 route: {path}"}, 404)
            return True

        pid, sub = m_proj.group(1), m_proj.group(2)
        p_ctx = ctx_fn(pid)
        if p_ctx is None:
            handler._json({"error": f"no such project: {pid}"}, 404)
            return True

        if sub == "chainage":
            _authorize(handler, "project:read", project_id=pid)
            state = rt.state_store.get_chainage_state(p_ctx["dir"], pid)
            handler._json(state)
            return True

        if sub == "bim/state":
            _authorize(handler, "bim:read", project_id=pid)
            ch_state = rt.state_store.get_chainage_state(p_ctx["dir"], pid)
            handler._json(rt.bim_service.get_bim_sync_state(pid, p_ctx["dir"], ch_state))
            return True

        if sub == "gis/vector":
            _authorize(handler, "map:read", project_id=pid)
            zoom = int((qs.get("zoom") or ["15"])[0])
            ch_state = rt.state_store.get_chainage_state(p_ctx["dir"], pid)
            handler._json(rt.gis_cache.get_corridor_geojson(pid, p_ctx["dir"], ch_state, zoom=zoom))
            return True

        if sub == "media-url":
            auth_ctx = _authorize(handler, "media:read", project_id=pid)
            category = (qs.get("category") or ["raw"])[0]
            filename = (qs.get("filename") or [""])[0]
            if not filename:
                handler._json({"error": "filename query parameter required"}, 400)
                return True
            key = rt.storage.build_key(auth_ctx.tenant_id, pid, category, filename)
            handler._json(rt.storage.generate_presigned_url(key, auth_ctx.tenant_id))
            return True

        if sub == "events":
            # Allow token either in Authorization header or ?token= for browser EventSource
            token = _bearer_token(handler) or (qs.get("token") or [""])[0]
            rt.auth.authorize(token, permission="project:read", project_id=pid)
            once = (qs.get("once") or ["0"])[0] in ("1", "true", "yes")
            wait_s = min(10.0, float((qs.get("timeout") or ["2.0"])[0]))

            handler.send_response(200)
            handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
            handler.send_header("Connection", "close" if once else "keep-alive")
            handler.end_headers()
            if once:
                handler.close_connection = True

            sub_q = rt.event_bus.subscribe(pid)
            try:
                _send_sse_event(handler, "connected", {"project_id": pid})
                for hist_ev in rt.event_bus.recent_events(pid, limit=5):
                    _send_sse_event(handler, hist_ev.get("type", "update"), hist_ev)
                if once:
                    return True
                try:
                    ev = sub_q.get(timeout=wait_s)
                    _send_sse_event(handler, ev.get("type", "update"), ev)
                except queue.Empty:
                    _send_sse_event(handler, "heartbeat", {"project_id": pid})
                handler.close_connection = True
            finally:
                rt.event_bus.unsubscribe(pid, sub_q)
            return True

    except AuthenticationError as exc:
        handler._json({"error": str(exc)}, 401)
        return True
    except (AuthorizationError, PresignedURLError) as exc:
        handler._json({"error": str(exc)}, 403)
        return True
    except ValueError as exc:
        handler._json({"error": str(exc)}, 400)
        return True
    return True


def handle_v2_post(
    handler,
    path: str,
    ctx_fn: Callable[[Optional[str]], Any],
    projects_store_mod: Any,
) -> bool:
    """Handle POST /api/v2/... routes. Returns True if matched & handled."""
    if not path.startswith("/api/v2/"):
        return False

    rt = get_enterprise_runtime()
    try:
        if path == "/api/v2/auth/register":
            body = _parse_json_body(handler)
            res = rt.auth.register_tenant_and_admin(
                org_name=str(body.get("org_name") or "Enterprise Org"),
                admin_email=str(body.get("email") or ""),
                password=str(body.get("password") or ""),
                tenant_id=body.get("tenant_id"),
            )
            handler._json(res, 201)
            return True

        if path == "/api/v2/auth/login":
            body = _parse_json_body(handler)
            res = rt.auth.authenticate(
                email=str(body.get("email") or ""),
                password=str(body.get("password") or ""),
            )
            handler._json(res, 200)
            return True

        if path == "/api/v2/auth/users":
            actor = _authorize(handler, "tenant:manage")
            body = _parse_json_body(handler)
            res = rt.auth.create_user(
                actor=actor,
                email=str(body.get("email") or ""),
                password=str(body.get("password") or ""),
                role=str(body.get("role") or "engineer"),
            )
            handler._json(res, 201)
            return True

        if path == "/api/v2/projects":
            actor = _authorize(handler, "project:create")
            body = _parse_json_body(handler)
            meta = projects_store_mod.create_project(
                name=(body.get("name") or "Project").strip() or "Project",
                description=(body.get("description") or "").strip()[:300],
                site_type=str(body.get("site_type") or "building").strip(),
                geo_clustering=body.get("geo_clustering") if isinstance(body.get("geo_clustering"), dict) else None,
                stages=body.get("stages") if isinstance(body.get("stages"), list) else None,
                macro_milestones=body.get("macro_milestones") if isinstance(body.get("macro_milestones"), list) else None,
                taxonomy=body.get("taxonomy") if isinstance(body.get("taxonomy"), list) else None,
                stages_input=body.get("stages_input") if isinstance(body.get("stages_input"), list) else None,
            )
            rt.auth.assign_project_tenant(meta["id"], actor.tenant_id)
            meta["tenant_id"] = actor.tenant_id
            handler._json(meta, 201)
            return True

        m_batch = re.fullmatch(r"/api/v2/projects/([a-z0-9][a-z0-9-]{0,63})/batch-analyze", path)
        if m_batch:
            pid = m_batch.group(1)
            actor = _authorize(handler, "capture:analyze", project_id=pid)
            p_ctx = ctx_fn(pid)
            if p_ctx is None:
                handler._json({"error": f"no such project: {pid}"}, 404)
                return True

            body = _parse_json_body(handler)
            filename = Path(str(body.get("filename") or "capture.jpg")).name
            b64 = str(body.get("image_b64") or "")
            if not b64:
                handler._json({"error": "image_b64 is required"}, 400)
                return True
            img_bytes = decode_base64_image(b64)
            res = rt.analyze_capture(
                ctx=actor,
                project_id=pid,
                project_dir=p_ctx["dir"],
                filename=filename,
                image_bytes=img_bytes,
                gps=body.get("gps"),
                chainage=body.get("chainage"),
                date=body.get("date"),
                render_overlays=bool(body.get("render_overlays", True)),
            )
            handler._json(res, 200)
            return True

        handler._json({"error": f"unknown v2 POST route: {path}"}, 404)
        return True

    except AuthenticationError as exc:
        handler._json({"error": str(exc)}, 401)
        return True
    except AuthorizationError as exc:
        handler._json({"error": str(exc)}, 403)
        return True
    except QueueBackpressureError as exc:
        handler._json({"error": str(exc)}, 429)
        return True
    except ValueError as exc:
        handler._json({"error": str(exc)}, 400)
        return True
