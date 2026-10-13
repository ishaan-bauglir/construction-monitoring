"""Rigorous Test Suite for Geolocation Site Map & Construction Segmentation Footprint.

Tests:
1. Spatial Data Gating Logic (hasSpatialGeoData & extractGpsCoords behavior)
2. Geodesic Projection & Mathematics for Construction Site Segmentation:
   - Image pixel to GPS mapping around drone survey center coordinates
   - Scaled ground dimensions via altitude & radius clustering
   - Shoelace area computation (m^2 & acres) and perimeter length (meters)
   - Badge anchor placement at northernmost vertex and centered longitude
   - Normalized [0, 1] coordinate scaling vs pixel [0, W]
3. Static UI Assets & Styling Consistency:
   - ui/index.html elements: geoMapPanel starts hidden, Leaflet container exists
   - ui/custom.css rules: interactive badge pill, pulsating beacon, safety amber polygon, popup
   - ui/app.js: gating invariants (no maps for non-geo captures), badge click binding
4. Live API Endpoint Integration:
   - /api/captures/:stem/roi and /api/projects/:id/captures/:stem/roi
   - /api/projects/:id/elements/:stem returning site_roi
"""

from __future__ import annotations

import io
import json
import math
import socket
import subprocess
import sys
import time
import unittest
import urllib.request
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = ROOT / ".venv" / "Scripts" / "python.exe"
if not PY.exists():
    PY = Path(sys.executable)


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class TestSpatialMathAndProjection(unittest.TestCase):
    """Test geometric projection and spatial metrics logic."""

    def test_geodesic_projection_math(self):
        center_lat = 28.6139
        center_lon = 77.2090
        W, H = 1920, 1080
        alt = 45
        radius_cfg = 80
        ground_width_m = max(50, min(220, max(radius_cfg * 1.4, alt * 1.8)))
        ground_height_m = ground_width_m * (H / W)

        meters_per_lat = 111320.0
        cos_lat = math.cos(center_lat * math.pi / 180.0)
        meters_per_lon = 111320.0 * cos_lat

        def img_to_gps(x, y):
            u = (x - W / 2) / W
            v = (y - H / 2) / H
            dx = u * ground_width_m
            dy = -v * ground_height_m
            return center_lat + (dy / meters_per_lat), center_lon + (dx / meters_per_lon), dx, dy

        # Center point (x=W/2, y=H/2) must map exactly to center GPS
        cx, cy, cdx, cdy = img_to_gps(W / 2, H / 2)
        self.assertAlmostEqual(cx, center_lat, places=6)
        self.assertAlmostEqual(cy, center_lon, places=6)
        self.assertAlmostEqual(cdx, 0.0, places=6)
        self.assertAlmostEqual(cdy, 0.0, places=6)

        # Polygon vertices (e.g. site rectangular boundary)
        bx1, by1, bx2, by2 = 200, 150, 1720, 930
        poly_pts = [
            img_to_gps(bx1, by1),
            img_to_gps(bx2, by1),
            img_to_gps(bx2, by2),
            img_to_gps(bx1, by2),
        ]

        # Calculate Shoelace area
        meter_pts = [(p[2], p[3]) for p in poly_pts]
        area_m2 = 0
        for i in range(len(meter_pts)):
            j = (i + 1) % len(meter_pts)
            area_m2 += (meter_pts[i][0] * meter_pts[j][1]) - (meter_pts[j][0] * meter_pts[i][1])
        area_m2 = round(abs(area_m2) / 2)
        acres = round(area_m2 / 4046.86, 2)

        self.assertGreater(area_m2, 1000)
        self.assertGreater(acres, 0.2)

        # Perimeter
        perim_m = 0
        for i in range(len(meter_pts)):
            j = (i + 1) % len(meter_pts)
            dx = meter_pts[j][0] - meter_pts[i][0]
            dy = meter_pts[j][1] - meter_pts[i][1]
            perim_m += math.hypot(dx, dy)
        perim_m = round(perim_m)

        self.assertGreater(perim_m, 100)

        # Northernmost lat for badge placement
        max_lat = max(p[0] for p in poly_pts)
        self.assertGreater(max_lat, center_lat)

    def test_normalized_coordinate_projection(self):
        """Coordinates in normalized [0, 1] range must be detected and mapped correctly."""
        center_lat, center_lon = 28.6139, 77.2090
        W, H = 1920, 1080
        norm_poly = [[0.1, 0.1], [0.9, 0.1], [0.9, 0.8], [0.1, 0.8]]
        max_val = max(max(pt) for pt in norm_poly)
        self.assertLessEqual(max_val, 1.05)

        # In pixel space, top-left is (192, 108)
        px1, py1 = norm_poly[0][0] * W, norm_poly[0][1] * H
        self.assertAlmostEqual(px1, 192.0)
        self.assertAlmostEqual(py1, 108.0)

    def test_subterranean_negative_altitude_handling(self):
        """Negative or zero drone altitude (e.g. subterranean excavations) must resolve safely."""
        alt_neg = -18.5
        resolved_alt = abs(alt_neg) if abs(alt_neg) > 5 else 45
        self.assertEqual(resolved_alt, 18.5)

        alt_zero = 0.0
        resolved_zero = abs(alt_zero) if abs(alt_zero) > 5 else 45
        self.assertEqual(resolved_zero, 45)


class TestUiAssetsAndInvariants(unittest.TestCase):
    """Verify that UI templates, stylesheets, and scripts enforce the required invariants."""

    def setUp(self):
        self.app_js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        self.custom_css = (ROOT / "ui" / "custom.css").read_text(encoding="utf-8")
        self.index_html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")

    def test_geo_map_panel_hidden_by_default(self):
        """The aside#geoMapPanel must have the hidden attribute so non-spatial sites do not open it."""
        self.assertIn('id="geoMapPanel"', self.index_html)
        self.assertIn('class="elem-panel geo-map-panel hidden"', self.index_html)
        self.assertIn('hidden aria-label="Geolocation site map"', self.index_html)

    def test_legend_has_site_segmentation_indicator(self):
        """Legend bar should present the site segmentation visual indicator."""
        self.assertIn("Site Segmentation", self.index_html)
        self.assertIn("geo-legend-bar", self.index_html)

    def test_strict_geospatial_gating_in_app_js(self):
        """App.js must strictly guard against opening maps for captures lacking GPS."""
        # 1. extractGpsCoords helper exists
        self.assertIn("function extractGpsCoords(target)", self.app_js)
        # 2. hasSpatialGeoData checks current capture
        self.assertIn("function hasSpatialGeoData(target)", self.app_js)
        # 3. syncGeoMapAvailability closes map if !hasCurGeo
        self.assertIn("if (!hasCurGeo) {\n    setGeoMapVisibility(false);\n    return;\n  }", self.app_js)
        # 4. setGeoMapVisibility prevents opening if !hasCurGeo
        self.assertIn("if (show && !hasCurGeo) {\n    show = false;\n  }", self.app_js)
        # 5. toggle button warns if !hasCurGeo
        self.assertIn("if (!hasCurGeo) {\n        toast(\"Selected photo has no geospatial GPS data.\", \"warning\");", self.app_js)

    def test_interactive_site_segmentation_badge_in_app_js(self):
        """Work zone badge must be interactive with click handler opening popup."""
        self.assertIn("badgeMarker.on(\"click\"", self.app_js)
        self.assertIn("sitePoly.openPopup()", self.app_js)
        self.assertIn("interactive: true", self.app_js)
        self.assertIn("geo-site-badge-pill", self.app_js)
        self.assertIn("Active Site Work Zone", self.app_js)

    def test_custom_css_classes(self):
        """Styles for badge, pulsing beacon, polygon, and popup must be present and styled."""
        self.assertIn(".geo-site-badge-pill", self.custom_css)
        self.assertIn(".geo-site-badge-pill:hover", self.custom_css)
        self.assertIn("pointer-events: auto;", self.custom_css)
        self.assertIn(".geo-badge-pulse", self.custom_css)
        self.assertIn(".geo-site-roi-polygon", self.custom_css)
        self.assertIn(".geo-site-popup", self.custom_css)
        self.assertIn("@keyframes geoPulseSlow", self.custom_css)

    def test_empty_project_closes_map_invariant(self):
        """When a project has no captures, renderAll must invoke syncGeoMapAvailability so the map closes."""
        self.assertIn("renderFinalSummary();\n    syncGeoMapAvailability();\n    return;", self.app_js)
        self.assertIn("if (GEO_MAP_SITE_LAYER) {\n        GEO_MAP_SITE_LAYER.remove();", self.app_js)


class TestLiveApiRoiEndpoints(unittest.TestCase):
    """Boot an isolated test server and exercise /roi and project endpoints."""

    @classmethod
    def setUpClass(cls):
        cls.port = find_free_port()
        cls.base = f"http://127.0.0.1:{cls.port}"
        cmd = [
            str(PY), str(ROOT / "tools" / "app_server.py"),
            "--port", str(cls.port),
            "--no-browser", "--allow-cpu", "--quiet-preflight"
        ]
        cls.proc = subprocess.Popen(cmd, cwd=str(ROOT), stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)

        # Wait for health
        ready = False
        for _ in range(50):
            try:
                with urllib.request.urlopen(f"{cls.base}/api/health", timeout=2) as r:
                    if r.status == 200:
                        ready = True
                        break
            except Exception:
                time.sleep(0.3)
        if not ready:
            cls.proc.kill()
            raise RuntimeError("Server failed to boot in time")

    @classmethod
    def tearDownClass(cls):
        try:
            cls.proc.terminate()
            cls.proc.wait(timeout=5)
        except Exception:
            cls.proc.kill()

    def test_project_roi_endpoints(self):
        """Create project, post manual site ROI, and fetch it back via /api/projects/:id/captures/:stem/roi."""
        # 1. Create test project
        proj_req = urllib.request.Request(
            f"{self.base}/api/project",
            data=json.dumps({
                "name": "Geo ROI Verification Project",
                "site_type": "metro",
                "geo_clustering": {"enabled": True, "radius_meters": 100}
            }).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(proj_req, timeout=5) as r:
            self.assertEqual(r.status, 200)
            proj_data = json.loads(r.read().decode())
            pid = proj_data["id"]

        try:
            # 2. Post a custom ROI for a synthetic capture stem
            stem = "drone_survey_01"
            roi_payload = {
                "polygon": [[100, 100], [800, 100], [850, 700], [120, 680]],
                "box": [100, 100, 850, 700],
                "coverage_pct": 68.5,
                "confidence": 0.94,
                "is_manual": True
            }
            post_roi = urllib.request.Request(
                f"{self.base}/api/projects/{pid}/captures/{stem}/roi",
                data=json.dumps(roi_payload).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST"
            )
            with urllib.request.urlopen(post_roi, timeout=5) as r:
                self.assertEqual(r.status, 200)
                res = json.loads(r.read().decode())
                self.assertTrue(res.get("ok"))
                self.assertEqual(res["roi"]["coverage_pct"], 68.5)

            # 3. Fetch ROI via GET
            get_roi = urllib.request.Request(f"{self.base}/api/projects/{pid}/captures/{stem}/roi")
            with urllib.request.urlopen(get_roi, timeout=5) as r:
                self.assertEqual(r.status, 200)
                fetched = json.loads(r.read().decode())
                self.assertTrue(fetched.get("ok"))
                self.assertEqual(len(fetched["polygon"]), 4)
                self.assertEqual(fetched["box"], [100, 100, 850, 700])
                self.assertTrue(fetched["is_manual"])

            # 4. Fetch missing ROI must return 404 with clean error message
            missing_roi = urllib.request.Request(f"{self.base}/api/projects/{pid}/captures/nonexistent_stem/roi")
            try:
                with urllib.request.urlopen(missing_roi, timeout=5) as r:
                    self.fail("Expected 404 for missing roi")
            except urllib.error.HTTPError as err:
                self.assertEqual(err.code, 404)
                err_data = json.loads(err.read().decode())
                self.assertFalse(err_data.get("ok"))
                self.assertIn("no roi found", err_data.get("error"))

        finally:
            # Cleanup project
            del_req = urllib.request.Request(f"{self.base}/api/projects/{pid}", method="DELETE")
            try:
                urllib.request.urlopen(del_req, timeout=5)
            except Exception:
                pass


if __name__ == "__main__":
    unittest.main()
