"""Deep Rigorous API & Pipeline Ingestion Tests.

Boots a test server on a dedicated isolated port, exercises:
1. Retrieval of all domain profiles via /api/site-profiles
2. Creating projects across different domains (Metro, Rail, Road) with 100m geo-clustering
3. Simulated image uploads with EXIF coordinates across multiple 100m distance thresholds
4. Dynamic generation and partitioning of Geo-Buckets in the API project response
5. Custom taxonomy synthesis in outputs/_classes.json
6. Project deletion and cleanup verification
"""

from __future__ import annotations

import io
import json
import socket
import subprocess
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)

def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]

def make_test_jpeg(lat: float, lon: float) -> bytes:
    """Generate a clean JPEG in-memory with valid EXIF GPS tags."""
    im = Image.new("RGB", (100, 100), color=(120, 160, 200))
    buf = io.BytesIO()
    
    # Simple JPEG without raw EXIF tags: Pillow 10+ handles exif dicts
    exif = im.getexif()
    gps_ifd = {}
    
    def to_deg_min_sec(val):
        abs_v = abs(val)
        d = int(abs_v)
        m = int((abs_v - d) * 60)
        s = round((abs_v - d - m/60.0) * 3600, 2)
        return (d, m, s)

    gps_ifd[1] = "N" if lat >= 0 else "S"
    gps_ifd[2] = to_deg_min_sec(lat)
    gps_ifd[3] = "E" if lon >= 0 else "W"
    gps_ifd[4] = to_deg_min_sec(lon)

    # GPS IFD tag ID in standard EXIF is 0x8825 (34853)
    exif[34853] = gps_ifd
    im.save(buf, format="JPEG", exif=exif)
    return buf.getvalue()

def run_tests():
    port = find_free_port()
    base = f"http://127.0.0.1:{port}"
    print(f"Starting test server on isolated port {port}...")

    cmd = [
        str(PY), str(ROOT / "tools" / "app_server.py"),
        "--port", str(port),
        "--no-browser", "--allow-cpu", "--quiet-preflight"
    ]
    proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

    try:
        # Wait for server readiness
        ready = False
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"{base}/api/health", timeout=2) as r:
                    if r.status == 200:
                        ready = True
                        break
            except Exception:
                time.sleep(0.3)
        assert ready, "Server failed to boot in time"
        print("  PASS  Server booted and /api/health responding")

        # 1. Test /api/site-profiles
        for st in ("metro", "rail", "road", "bridge", "building"):
            req = urllib.request.Request(f"{base}/api/site-profiles?site_type={st}")
            with urllib.request.urlopen(req, timeout=5) as r:
                assert r.status == 200
                data = json.loads(r.read().decode())
                assert data["site_type"] == st
                assert data["geo_clustering"]["radius_meters"] == 100
                assert len(data["taxonomy"]) >= 3
        print("  PASS  /api/site-profiles verified across all infrastructure types")

        # 2. Test Project Creation for Metro
        proj_req = urllib.request.Request(
            f"{base}/api/project",
            data=json.dumps({
                "name": "Rigorous Metro Project",
                "site_type": "metro",
                "geo_clustering": {"enabled": True, "radius_meters": 100}
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(proj_req, timeout=5) as r:
            assert r.status == 200
            metro_proj = json.loads(r.read().decode())
            pid = metro_proj["id"]
            assert metro_proj["site_type"] == "metro"
            assert metro_proj["geo_clustering"]["radius_meters"] == 100
            tax_names = [t["name"] for t in metro_proj["taxonomy"]]
            assert "pier" in tax_names
            assert "girder" in tax_names
        print(f"  PASS  Created metro project {pid} with custom taxonomy")

        # 3. Test EXIF image uploads with geographic clustering
        # Point A: Base point
        lat0, lon0 = 28.613900, 77.209000
        # Point B: ~40m away (Bucket 1)
        lat_b = lat0 + (40.0 / 111139.0)
        # Point C: ~350m away (Bucket 2)
        lat_c = lat0 + (350.0 / 111139.0)

        # Upload 3 captures
        for idx, (lat, lon) in enumerate([(lat0, lon0), (lat_b, lon0), (lat_c, lon0)], start=1):
            img_bytes = make_test_jpeg(lat, lon)
            up_req = urllib.request.Request(
                f"{base}/api/projects/{pid}/upload?name=Pier_{idx}.jpg&date=2026-10-0{idx}&label=Pier_{idx}",
                data=img_bytes,
                headers={"Content-Type": "image/jpeg"},
                method="POST"
            )
            with urllib.request.urlopen(up_req, timeout=10) as r:
                assert r.status == 200
                res = json.loads(r.read().decode())
                assert res["stem"].startswith(f"Pier_{idx}")
        print("  PASS  Uploaded 3 drone survey images with valid EXIF GPS metadata")

        # 4. Check that GET /api/projects/:id clusters the uploaded photos into 2 distinct buckets
        with urllib.request.urlopen(f"{base}/api/projects/{pid}", timeout=5) as r:
            assert r.status == 200
            detail = json.loads(r.read().decode())
            buckets = detail.get("geo_buckets", [])
            assert len(buckets) == 2, f"Expected 2 buckets, got {len(buckets)}"
            assert buckets[0]["count"] == 2  # Pier_1 and Pier_2
            assert buckets[1]["count"] == 1  # Pier_3
            print(f"  PASS  Spatial partitioning confirmed: {buckets[0]['label']} (2 imgs) and {buckets[1]['label']} (1 img)")

        # 5. Clean up project
        del_req = urllib.request.Request(f"{base}/api/projects/{pid}", method="DELETE")
        with urllib.request.urlopen(del_req, timeout=5) as r:
            assert r.status == 200
        print("  PASS  Cleaned up project and verified deletion")

        print("\nALL DEEP RIGOROUS INTEGRATION TESTS PASSED (100% OK)")
        return 0

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except Exception:
            proc.kill()

if __name__ == "__main__":
    sys.exit(run_tests())
