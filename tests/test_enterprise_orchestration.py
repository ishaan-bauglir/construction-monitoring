"""Comprehensive Verification Suite for Multi-User 4x H200 Enterprise Orchestration."""

from __future__ import annotations

import base64
import functools
import io
import json
import sys
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools"))

from enterprise.auth import (
    AuthenticationError,
    AuthorizationError,
    TenantAccountStore,
    create_access_token,
    verify_token,
)
from enterprise.batch_orchestrator import (
    BatchedInferenceOrchestrator,
    QueueBackpressureError,
    letterbox_image,
)
from enterprise.bim_gis_service import BIMStateService, GISVectorCacheService
from enterprise.config import EnterpriseConfig
from enterprise.runtime import EnterpriseRuntime
from enterprise.state_store import ConcurrentProjectStateStore
from enterprise.storage import ObjectStorageService, PresignedURLError


def _make_test_image(w: int, h: int, color=(60, 110, 160), rect_color=(240, 200, 50)) -> Image.Image:
    im = Image.new("RGB", (w, h), color)
    draw = ImageDraw.Draw(im)
    draw.rectangle([w // 4, h // 4, (3 * w) // 4, (3 * h) // 4], fill=rect_color)
    return im


def _img_to_b64(im: Image.Image) -> str:
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def test_multitenant_auth_rbac_and_isolation(tmp_path):
    store = TenantAccountStore(tmp_path / "auth.json", jwt_secret="test-secret-123")

    # 1. Register two competing tenants
    org_a = store.register_tenant_and_admin("L&T Metro", "admin@ltmetro.com", "pass1234", tenant_id="lt-metro")
    org_b = store.register_tenant_and_admin("Tata Shipyard", "admin@tataship.com", "pass5678", tenant_id="tata-ship")

    assert org_a["tenant_id"] == "lt-metro"
    assert org_b["tenant_id"] == "tata-ship"

    # 2. Login and invite engineer + viewer in Org A
    ctx_admin_a = verify_token(org_a["access_token"], secret="test-secret-123")
    eng_a = store.create_user(ctx_admin_a, "eng@ltmetro.com", "engpass", role="engineer")
    view_a = store.create_user(ctx_admin_a, "view@ltmetro.com", "viewpass", role="viewer")

    assert eng_a["tenant_id"] == "lt-metro"
    assert view_a["role"] == "viewer"

    tok_eng_a = store.authenticate("eng@ltmetro.com", "engpass")["access_token"]
    tok_view_a = store.authenticate("view@ltmetro.com", "viewpass")["access_token"]

    # Bind project to Org A
    store.assign_project_tenant("metro-line-3", "lt-metro")

    # 3. RBAC enforcement
    assert store.authorize(tok_eng_a, "capture:analyze", "metro-line-3").role == "engineer"
    assert store.authorize(tok_view_a, "project:read", "metro-line-3").role == "viewer"
    with pytest.raises(AuthorizationError):
        store.authorize(tok_view_a, "capture:analyze", "metro-line-3")

    # 4. Cross-tenant isolation (Org B admin cannot access Org A project)
    with pytest.raises(AuthorizationError):
        store.authorize(org_b["access_token"], "project:read", "metro-line-3")

    # 5. Tampered / expired JWT rejection
    with pytest.raises(AuthenticationError):
        verify_token(tok_eng_a[:-4] + "XXXX", secret="test-secret-123")
    expired = create_access_token("u1", "lt-metro", "admin", secret="test-secret-123", ttl_s=-5)
    with pytest.raises(AuthenticationError):
        verify_token(expired, secret="test-secret-123")


def test_presigned_storage_isolation_and_expiry(tmp_path):
    storage = ObjectStorageService(tmp_path / "buckets", signing_secret="s3-secret")
    key = storage.build_key("lt-metro", "metro-3", "raw", "drone_01.jpg")
    storage.put_bytes(key, b"FAKE_JPEG_DATA")

    # Valid presigned URL works
    signed = storage.generate_presigned_url(key, tenant_id="lt-metro", ttl_s=60)
    from urllib.parse import parse_qs, urlsplit
    parsed = urlsplit(signed["url"])
    qs = parse_qs(parsed.query)
    resolved = storage.verify_presigned_access(key, int(qs["expires"][0]), qs["sig"][0])
    assert resolved.read_bytes() == b"FAKE_JPEG_DATA"

    # Cross-tenant mint rejected
    with pytest.raises(PresignedURLError):
        storage.generate_presigned_url(key, tenant_id="tata-ship", ttl_s=60)

    # Tampered signature rejected
    with pytest.raises(PresignedURLError):
        storage.verify_presigned_access(key, int(qs["expires"][0]), "tampered_sig")

    # Expired link rejected
    expired_signed = storage.generate_presigned_url(key, tenant_id="lt-metro", ttl_s=-10)
    ep = parse_qs(urlsplit(expired_signed["url"]).query)
    with pytest.raises(PresignedURLError):
        storage.verify_presigned_access(key, int(ep["expires"][0]), ep["sig"][0])

    # Path traversal rejected
    with pytest.raises(ValueError):
        storage.build_key("lt-metro", "../etc", "raw", "passwd")


def test_letterbox_and_dim0_batch_isolation_mixed_aspect_ratios(tmp_path):
    """Verify mixed image dimensions stack cleanly into dim-0 [N, 3, H, W] with 0% cross-interference."""
    orch = BatchedInferenceOrchestrator(
        max_batch_size=20,
        collector_timeout_s=0.060,
        target_input_size=256,
        render_workers=2,
    )
    try:
        img_4_3 = _make_test_image(640, 480)
        img_16_9 = _make_test_image(960, 540, color=(90, 60, 40))
        img_vert = _make_test_image(480, 800, color=(30, 120, 80))

        # First run img_4_3 completely alone to record baseline detections
        solo_res = orch.submit(
            project_id="solo",
            tenant_id="t1",
            site_type="metro",
            stem="solo_4_3",
            image=img_4_3,
            render_overlays=False,
        ).result(timeout=5.0)
        assert solo_res["batch_size"] == 1

        # Wait past collector window, then submit all 3 simultaneously
        f1 = orch.submit(project_id="p1", tenant_id="t1", site_type="metro", stem="m1", image=img_4_3, render_overlays=False)
        f2 = orch.submit(project_id="p2", tenant_id="t1", site_type="metro", stem="m2", image=img_16_9, render_overlays=False)
        f3 = orch.submit(project_id="p3", tenant_id="t1", site_type="metro", stem="m3", image=img_vert, render_overlays=False)

        r1, r2, r3 = f1.result(timeout=5.0), f2.result(timeout=5.0), f3.result(timeout=5.0)

        # Verify they rode the SAME stacked batch tensor!
        assert r1["batch_id"] == r2["batch_id"] == r3["batch_id"]
        assert r1["batch_size"] == 3
        assert r1["tensor_shape"] == [3, 3, 256, 256]

        # Zero accuracy drift: solo predictions for img_4_3 == batched predictions for img_4_3
        assert r1["detections"] == solo_res["detections"]

        # Verify un-letterboxed coordinates stay strictly inside each original image's pixels
        for res, (ow, oh) in ((r1, (640, 480)), (r2, (960, 540)), (r3, (480, 800))):
            assert res["width"] == ow and res["height"] == oh
            assert len(res["detections"]) > 0
            for d in res["detections"]:
                bx, by, bw, bh = d["box_xywh"]
                assert 0 <= bx and bx + bw <= ow + 0.5
                assert 0 <= by and by + bh <= oh + 0.5
    finally:
        orch.shutdown()


def test_max_batch_20_cap_and_backpressure_and_affinity_routing(tmp_path):
    """Verify strict 20-image batch cap, domain-affinity GPU slot routing, prompt cache, and backpressure."""
    orch = BatchedInferenceOrchestrator(
        max_batch_size=20,
        collector_timeout_s=0.050,
        max_queue_backpressure=100,
        target_input_size=256,
        render_workers=4,
    )
    try:
        img = _make_test_image(320, 240)
        metro_tax = [{"name": "pier", "color": "#FF3B30"}, {"name": "girder", "color": "#BF5AF2"}]

        # Submit 25 metro captures concurrently -> must cap max batch at 20 (20 + 5)
        futs = [
            orch.submit(
                project_id=f"metro-proj-{i % 3}",
                tenant_id="t1",
                site_type="metro",
                stem=f"img_{i}",
                image=img,
                taxonomy=metro_tax,
                output_dir=tmp_path / f"out_{i}",
                render_overlays=(i < 2),
            )
            for i in range(25)
        ]
        results = [f.result(timeout=10.0) for f in futs]
        assert len(results) == 25
        assert all(r["batch_size"] <= 20 for r in results)
        assert all(r["affinity"] == "linear_infra" and r["gpu_slot"] == 0 for r in results)

        # Also submit building (slot 1) and shipyard (slot 2)
        rb = orch.submit(project_id="b1", tenant_id="t1", site_type="building", stem="b1", image=img, render_overlays=False).result(timeout=5.0)
        rs = orch.submit(project_id="s1", tenant_id="t1", site_type="shipyard", stem="s1", image=img, render_overlays=False).result(timeout=5.0)
        assert rb["affinity"] == "vertical" and rb["gpu_slot"] == 1
        assert rs["affinity"] == "industrial" and rs["gpu_slot"] == 2

        m = orch.metrics()
        assert m["max_observed_batch"] <= 20
        assert m["prompt_cache_hits"] >= 24  # 25 identical-taxonomy metro runs hit cache 24 times!

        # Verify async render outputs settled cleanly for the first 2 images
        orch.wait_renders(timeout_s=10.0)
        for i in range(2):
            out = tmp_path / f"out_{i}"
            assert (out / f"img_{i}_instances.json").is_file()
            assert (out / f"img_{i}_boxes.png").is_file()
            assert (out / f"img_{i}_masks.png").is_file()
            assert (out / f"img_{i}_annotated.png").is_file()
    finally:
        orch.shutdown()

    # Backpressure rejection test (queue depth > max_queue_backpressure -> QueueBackpressureError)
    gate = threading.Event()

    def slow_forward(batch_tensor, items, device, cache, lock):
        gate.wait(timeout=2.0)
        return [[] for _ in items], 0, len(items)

    bp_orch = BatchedInferenceOrchestrator(
        max_batch_size=1,
        collector_timeout_s=0.005,
        max_queue_backpressure=2,
        target_input_size=128,
        batch_forward_fn=slow_forward,
    )
    try:
        small_img = _make_test_image(128, 128)
        # Occupy worker + fill queue past 2
        f_list = []
        rejected = False
        for i in range(10):
            try:
                f_list.append(bp_orch.submit(project_id="p", tenant_id="t", site_type="metro", stem=f"bp_{i}", image=small_img, render_overlays=False))
            except QueueBackpressureError:
                rejected = True
                break
        assert rejected, "Expected QueueBackpressureError when exceeding max_queue_backpressure"
    finally:
        gate.set()
        bp_orch.shutdown()


def test_concurrent_same_project_uploads_chainage_and_dedup(tmp_path):
    """Simulate multiple users uploading simultaneously to the SAME project without overwriting chainage."""
    cfg = EnterpriseConfig(root=tmp_path, max_batch_size=20, collector_timeout_s=0.025, target_input_size=256)
    rt = EnterpriseRuntime(cfg=cfg)
    try:
        org = rt.auth.register_tenant_and_admin("CMRL", "pm@cmrl.in", "secret123", tenant_id="cmrl")
        ctx = rt.auth.authorize(org["access_token"], "capture:analyze")
        rt.auth.assign_project_tenant("cmrl-phase2", "cmrl")

        proj_dir = tmp_path / "projects" / "cmrl-phase2"
        (proj_dir / "uploads").mkdir(parents=True, exist_ok=True)
        (proj_dir / "outputs").mkdir(parents=True, exist_ok=True)
        (proj_dir / "project.json").write_text(json.dumps({
            "id": "cmrl-phase2",
            "site_type": "metro",
            "taxonomy": [{"name": "pier", "ifc": "IfcColumn", "color": "#FF3B30"}],
        }), encoding="utf-8")

        sub_q = rt.event_bus.subscribe("cmrl-phase2")
        img_bytes = base64.b64decode(_img_to_b64(_make_test_image(640, 480)))

        # 8 concurrent uploads across 2 chainage stations, with overlapping GPS views
        jobs = [
            ("user_a_01.jpg", [12.9494, 80.2386], "CH 14+200"),
            ("user_b_01.jpg", [12.9510, 80.2400], "CH 14+350"),
            ("user_a_02.jpg", [12.9494, 80.2386], "CH 14+200"),  # Same spot -> triggers spatial dedup!
            ("user_b_02.jpg", [12.9510, 80.2400], "CH 14+350"),
            ("user_a_03.jpg", [12.9530, 80.2420], "CH 14+500"),
            ("user_b_03.jpg", [12.9550, 80.2440], "CH 14+650"),
            ("user_a_04.jpg", [12.9570, 80.2460], "CH 14+800"),
            ("user_b_04.jpg", [12.9590, 80.2480], "CH 14+950"),
        ]

        def _upload_one(spec):
            fname, gps, ch = spec
            return rt.analyze_capture(
                ctx=ctx,
                project_id="cmrl-phase2",
                project_dir=proj_dir,
                filename=fname,
                image_bytes=img_bytes,
                gps=gps,
                chainage=ch,
                render_overlays=True,
            )

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(_upload_one, jobs))

        assert len(results) == 8
        assert all(r["ok"] for r in results)

        # Verify ZERO lost captures and accurate Chainage Graph!
        final_chainage = rt.state_store.get_chainage_state(proj_dir, "cmrl-phase2")
        assert final_chainage["n_captures"] == 8
        station_names = {s["chainage"] for s in final_chainage["stations"]}
        assert station_names == {"CH 14+200", "CH 14+350", "CH 14+500", "CH 14+650", "CH 14+800", "CH 14+950"}
        assert final_chainage["duplicates_prevented"] > 0

        # Verify SSE room received all 8 live chainage_updated events
        events = []
        while not sub_q.empty():
            events.append(sub_q.get_nowait())
        assert len(events) == 8
        assert all(e["type"] == "chainage_updated" for e in events)

        # Verify 3D BIM Digital Twin sync & GIS Vector Cache (0% GPU)
        bim_state = rt.bim_service.get_bim_sync_state("cmrl-phase2", proj_dir, final_chainage)
        assert bim_state["gpu_compute_used_pct"] == 0.0
        assert bim_state["total_synced_elements"] > 0
        assert any(el["ifc_type"] == "IfcColumn" and el["color"] == "#15803D" for el in bim_state["element_states"].values())

        gis_miss = rt.gis_cache.get_corridor_geojson("cmrl-phase2", proj_dir, final_chainage, zoom=15)
        gis_hit = rt.gis_cache.get_corridor_geojson("cmrl-phase2", proj_dir, final_chainage, zoom=15)
        assert gis_miss["cache"] == "MISS"
        assert gis_hit["cache"] == "HIT"
        assert gis_hit["features"][0]["geometry"]["type"] == "LineString"

        rt.orchestrator.wait_renders(timeout_s=10.0)
    finally:
        rt.shutdown()


def test_end_to_end_http_v2_server_flow(tmp_path):
    """Spin up real app_server Handler over HTTP and verify /api/v2 auth, batching, BIM, GIS, SSE, and presigned media."""
    import app_server
    import projects_store as PS
    import enterprise.http_routes as V2

    V2.shutdown_enterprise_runtime()
    V2._RUNTIME = EnterpriseRuntime(cfg=EnterpriseConfig(root=tmp_path, target_input_size=256))

    handler_cls = functools.partial(app_server.Handler, directory=str(ROOT))
    httpd = app_server.ThreadingServer(("127.0.0.1", 0), handler_cls, ssl_context=None)
    port = httpd.server_address[1]
    srv_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    srv_thread.start()

    created_pid = None

    def _req(method: str, path: str, body: dict | None = None, token: str | None = None):
        data = json.dumps(body).encode("utf-8") if body is not None else None
        headers = {}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                raw = resp.read()
                ctype = resp.headers.get("Content-Type", "")
                if "application/json" in ctype:
                    return resp.status, json.loads(raw.decode("utf-8"))
                return resp.status, raw
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    try:
        # 1. Register 2 isolated organizations
        s1, reg_a = _req("POST", "/api/v2/auth/register", {
            "org_name": "E2E Metro Corp",
            "email": f"admin_a_{port}@metro.test",
            "password": "password123",
        })
        assert s1 == 201
        tok_a = reg_a["access_token"]

        s2, reg_b = _req("POST", "/api/v2/auth/register", {
            "org_name": "E2E Rival Corp",
            "email": f"admin_b_{port}@rival.test",
            "password": "password123",
        })
        assert s2 == 201
        tok_b = reg_b["access_token"]

        # Create a read-only viewer in Org A
        sv, _ = _req("POST", "/api/v2/auth/users", {
            "email": f"viewer_a_{port}@metro.test",
            "password": "viewerpass",
            "role": "viewer",
        }, token=tok_a)
        assert sv == 201
        _, login_v = _req("POST", "/api/v2/auth/login", {
            "email": f"viewer_a_{port}@metro.test",
            "password": "viewerpass",
        })
        tok_viewer_a = login_v["access_token"]

        # 2. Create Metro project under Org A
        sp, proj = _req("POST", "/api/v2/projects", {
            "name": f"e2e-orch-test-{port}",
            "site_type": "metro",
        }, token=tok_a)
        assert sp == 201
        created_pid = proj["id"]

        # 3. Verify RBAC & cross-tenant isolation over HTTP
        img_b64 = _img_to_b64(_make_test_image(640, 480))
        code_cross, _ = _req("GET", f"/api/v2/projects/{created_pid}/chainage", token=tok_b)
        assert code_cross == 403
        code_viewer, _ = _req("POST", f"/api/v2/projects/{created_pid}/batch-analyze", {
            "filename": "denied.jpg",
            "image_b64": img_b64,
        }, token=tok_viewer_a)
        assert code_viewer == 403

        # 4. Concurrent HTTP batch-analyze uploads to the same project
        def _post_upload(idx: int):
            return _req("POST", f"/api/v2/projects/{created_pid}/batch-analyze", {
                "filename": f"http_cap_{idx}.jpg",
                "image_b64": img_b64,
                "gps": [12.95 + idx * 0.002, 80.24],
                "chainage": f"CH 10+{idx}00",
                "render_overlays": False,
            }, token=tok_a)

        with ThreadPoolExecutor(max_workers=2) as pool:
            u_res = list(pool.map(_post_upload, [1, 2]))

        assert all(code == 200 and body["ok"] for code, body in u_res)

        # 5. Chainage Graph, BIM State, GIS Vector Cache, Presigned Media & SSE
        sc, ch_doc = _req("GET", f"/api/v2/projects/{created_pid}/chainage", token=tok_a)
        assert sc == 200 and ch_doc["n_captures"] == 2

        sb, bim_doc = _req("GET", f"/api/v2/projects/{created_pid}/bim/state", token=tok_a)
        assert sb == 200 and bim_doc["total_synced_elements"] > 0

        sg1, g1 = _req("GET", f"/api/v2/projects/{created_pid}/gis/vector?zoom=15", token=tok_a)
        sg2, g2 = _req("GET", f"/api/v2/projects/{created_pid}/gis/vector?zoom=15", token=tok_a)
        assert sg1 == 200 and g1["cache"] == "MISS"
        assert sg2 == 200 and g2["cache"] == "HIT"

        sm, media = _req("GET", f"/api/v2/projects/{created_pid}/media-url?category=raw&filename=http_cap_1.jpg", token=tok_a)
        assert sm == 200 and "sig=" in media["url"]
        s_dl, raw_img = _req("GET", media["url"])
        assert s_dl == 200 and len(raw_img) > 100

        s_bad, _ = _req("GET", media["url"] + "tamper")
        assert s_bad == 403

        s_sse, sse_bytes = _req("GET", f"/api/v2/projects/{created_pid}/events?once=1", token=tok_a)
        assert s_sse == 200 and b"event: chainage_updated" in sse_bytes

        s_met, met = _req("GET", "/api/v2/orchestrator/metrics", token=tok_a)
        assert s_met == 200 and met["orchestrator"]["total_completed"] >= 2
    finally:
        V2.shutdown_enterprise_runtime()
        httpd.shutdown()
        httpd.server_close()
        if created_pid:
            PS.delete_project(created_pid)


def test_worst_case_20_different_projects_and_high_concurrency_map_bim(tmp_path):
    """Worst-case: 20 distinct projects/taxonomies concurrently + 100 concurrent GIS/BIM reads."""
    orch = BatchedInferenceOrchestrator(
        max_batch_size=20,
        collector_timeout_s=0.040,
        target_input_size=256,
        render_workers=8,
    )
    gis_cache = GISVectorCacheService()
    bim_service = BIMStateService()
    try:
        img = _make_test_image(400, 300)
        site_types = ["metro", "building", "shipyard", "plant", "highway"]
        futs = []
        for i in range(20):
            cls_name = f"unique_elem_{i}"
            hex_col = f"#{(30 + i * 9) % 255:02X}{(80 + i * 7) % 255:02X}{(160 + i * 5) % 255:02X}"
            futs.append((
                i,
                cls_name,
                hex_col,
                orch.submit(
                    project_id=f"proj_{i}",
                    tenant_id=f"tenant_{i}",
                    site_type=site_types[i % len(site_types)],
                    stem=f"shot_{i}",
                    image=img,
                    taxonomy=[{"name": cls_name, "color": hex_col}],
                    output_dir=tmp_path / f"proj_{i}" / "outputs",
                    render_overlays=True,
                ),
            ))

        # Verify each of the 20 projects gets ONLY its own taxonomy class & color (zero cross-project bleed)
        for i, cls_name, hex_col, fut in futs:
            res = fut.result(timeout=10.0)
            assert res["n_detections"] > 0
            assert all(d["class"] == cls_name and d["color"] == hex_col for d in res["detections"])

        # Async background render pool completes all 20 distinct projects cleanly
        render_res = orch.wait_renders(timeout_s=15.0)
        assert len([r for r in render_res if r.get("rendered")]) == 20
        for i in range(20):
            out = tmp_path / f"proj_{i}" / "outputs"
            assert (out / f"shot_{i}_annotated.png").is_file()
            assert (out / f"shot_{i}_boxes.png").is_file()
            assert (out / f"shot_{i}_masks.png").is_file()

        # 100 concurrent GIS vector reads + 100 concurrent 3D BIM sync reads (0% GPU)
        proj_dir = tmp_path / "proj_0"
        (proj_dir / "project.json").write_text(json.dumps({
            "id": "proj_0",
            "taxonomy": [{"name": "pier", "ifc": "IfcColumn", "color": "#FF3B30"}],
        }), encoding="utf-8")
        ch_state = {
            "stations": [
                {"chainage": "CH 01+000", "gps": [12.90, 80.22], "captures": ["c1"], "unique_counts": {"pier": 4}},
                {"chainage": "CH 02+000", "gps": [12.92, 80.23], "captures": ["c2"], "unique_counts": {"pier": 6}},
            ],
            "unique_totals": {"pier": 10},
        }
        with ThreadPoolExecutor(max_workers=20) as pool:
            gis_results = list(pool.map(lambda _: gis_cache.get_corridor_geojson("proj_0", proj_dir, ch_state, zoom=15), range(100)))
            bim_results = list(pool.map(lambda _: bim_service.get_bim_sync_state("proj_0", proj_dir, ch_state), range(100)))

        assert len(gis_results) == 100
        assert gis_cache.stats()["hits"] >= 99
        assert all(b["gpu_compute_used_pct"] == 0.0 and b["total_synced_elements"] == 10 for b in bim_results)
    finally:
        orch.shutdown()
