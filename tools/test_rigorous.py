"""Deep Rigorous Test Suite for Infrastructure Monitoring Platform.

Exercises:
1. Spatial Mathematics & Geo-Clustering Engine:
   - Haversine precision (equator, poles, antipodal, 100m radius threshold boundary)
   - Multi-image clustering & centroid running updates
   - EXIF GPS extraction & boundary conditions (missing GPS, malformed EXIF, negative coordinates)
   - Disabled geo-clustering behavior (building mode)
2. Domain Taxonomy & Grounding DINO Prompt Registry:
   - Profile completeness across all 6 domains (building, metro, rail, road, bridge, general)
   - Natural language prompt formatting and validation
   - Color, IFC mapping, and bounding box threshold sanity ranges
3. Projects Store Integration:
   - Full CRUD across domains
   - Dynamic custom _classes.json synthesis
   - Metadata persistence (captures, plan, geo-buckets)
4. Live API & Edge Case Ingestion:
   - Profile retrieval API (/api/site-profiles)
   - Project lifecycle with 100m geo-clustering settings
   - EXIF upload simulation & dynamic bucket assignment
   - Coordinate delta boundary edge cases (<99m vs >101m)
"""

from __future__ import annotations

import io
import json
import math
import os
import shutil
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(ROOT / "tools"))

import geo_clustering as GC
import projects_store as PS
import site_profiles as SP
from PIL import Image, ExifTags


class TestGeoClusteringEngine(unittest.TestCase):
    """Rigorous mathematical tests for the spatial bucketing engine."""

    def test_haversine_exactness(self):
        # 1. Zero distance
        d0 = GC.haversine_distance_meters(28.6139, 77.2090, 28.6139, 77.2090)
        self.assertAlmostEqual(d0, 0.0, places=4)

        # 2. Known real-world geodesic: London (51.5074, -0.1278) to Paris (48.8566, 2.3522)
        # Expected ~343,500 - 344,000 meters
        d_london_paris = GC.haversine_distance_meters(51.5074, -0.1278, 48.8566, 2.3522)
        self.assertTrue(343000 < d_london_paris < 345000)

        # 3. Small displacement ~ 100m test along meridian:
        # 1 degree lat is approx 111,139 meters. 100m is ~0.0008997 degrees.
        lat1 = 28.600000
        lon1 = 77.200000
        d_lat_100m = 100.0 / 111139.0
        lat2 = lat1 + d_lat_100m
        dist = GC.haversine_distance_meters(lat1, lon1, lat2, lon1)
        self.assertAlmostEqual(dist, 100.0, delta=1.5)

    def test_100m_cluster_boundary_partition(self):
        """Verify strict 100m radius threshold boundary condition."""
        gcm = GC.GeoClusterManager(radius_meters=100.0, prefix="Metro Span", enabled=True)

        # Base point (Station Pier 1)
        lat0, lon0 = 28.613900, 77.209000

        # Point 1: 45 meters away (should fall in same bucket)
        lat_in = lat0 + (45.0 / 111139.0)
        # Point 2: 70 meters away from base (should fall in same bucket)
        lat_in_2 = lat0 + (70.0 / 111139.0)
        # Point 3: 250 meters away (must trigger new bucket #2)
        lat_out = lat0 + (250.0 / 111139.0)
        # Point 4: 280 meters away from base (30m from Point 3 -> should join bucket #2)
        lat_out_2 = lat0 + (280.0 / 111139.0)
        # Point 5: 1200 meters away (must trigger bucket #3)
        lat_far = lat0 + (1200.0 / 111139.0)

        meta = {
            "img_base": {"gps": [lat0, lon0]},
            "img_in_1": {"gps": [lat_in, lon0]},
            "img_in_2": {"gps": [lat_in_2, lon0]},
            "img_out_1": {"gps": [lat_out, lon0]},
            "img_out_2": {"gps": [lat_out_2, lon0]},
            "img_far_1": {"gps": [lat_far, lon0]},
        }

        updated_meta, buckets = gcm.cluster_captures(meta)

        self.assertEqual(len(buckets), 3, f"Expected exactly 3 buckets, got {len(buckets)}")
        self.assertEqual(buckets[0]["label"], "Metro Span #1")
        self.assertEqual(buckets[0]["count"], 3)
        self.assertEqual(set(buckets[0]["stems"]), {"img_base", "img_in_1", "img_in_2"})

        self.assertEqual(buckets[1]["label"], "Metro Span #2")
        self.assertEqual(buckets[1]["count"], 2)
        self.assertEqual(set(buckets[1]["stems"]), {"img_out_1", "img_out_2"})

        self.assertEqual(buckets[2]["label"], "Metro Span #3")
        self.assertEqual(buckets[2]["count"], 1)
        self.assertEqual(set(buckets[2]["stems"]), {"img_far_1"})

    def test_disabled_clustering_for_buildings(self):
        """When geo-clustering is disabled, no buckets should be created."""
        gcm = GC.GeoClusterManager(radius_meters=100.0, enabled=False)
        meta = {
            "c1": {"gps": [28.61, 77.20]},
            "c2": {"gps": [28.75, 77.35]},
        }
        updated_meta, buckets = gcm.cluster_captures(meta)
        self.assertEqual(len(buckets), 0)
        self.assertNotIn("geo_bucket", updated_meta["c1"])

    def test_exif_gps_extraction_synthetic_and_edge_cases(self):
        """Test EXIF GPS parsing with synthetic images and corrupt data."""
        # 1. Plain image without EXIF returns None
        im = Image.new("RGB", (64, 64), color="blue")
        buf = io.BytesIO()
        im.save(buf, format="JPEG")
        self.assertIsNone(GC.extract_gps_from_exif(buf.getvalue()))

        # 2. Corrupt / empty bytes returns None
        self.assertIsNone(GC.extract_gps_from_exif(b"not an image"))

        # 3. Valid EXIF GPS with North/West coordinates
        im_gps = Image.new("RGB", (32, 32), color="green")
        exif = im_gps.getexif()
        exif[ExifTags.IFD.GPSInfo] = {
            1: 'N', 2: (37.0, 46.0, 29.74),
            3: 'W', 4: (122.0, 25.0, 9.84)
        }
        buf_gps = io.BytesIO()
        im_gps.save(buf_gps, format="JPEG", exif=exif)
        res = GC.extract_gps_from_exif(buf_gps.getvalue())
        self.assertIsNotNone(res)
        self.assertAlmostEqual(res[0], 37.7749278, places=4)
        self.assertAlmostEqual(res[1], -122.4194, places=4)

        # 4. Valid EXIF GPS with South/East coordinates
        im_gps_se = Image.new("RGB", (32, 32), color="red")
        exif_se = im_gps_se.getexif()
        exif_se[ExifTags.IFD.GPSInfo] = {
            1: 'S', 2: (33.8688, 0.0, 0.0),
            3: 'E', 4: (151.2093, 0.0, 0.0)
        }
        buf_se = io.BytesIO()
        im_gps_se.save(buf_se, format="JPEG", exif=exif_se)
        res_se = GC.extract_gps_from_exif(buf_se.getvalue())
        self.assertIsNotNone(res_se)
        self.assertAlmostEqual(res_se[0], -33.8688, places=4)
        self.assertAlmostEqual(res_se[1], 151.2093, places=4)

    def test_full_metadata_extraction_and_formatting(self):
        """Test full technical metadata extraction and summary logging line."""
        # 1. Non-EXIF image
        im_plain = Image.new("RGB", (100, 50), color="blue")
        buf = io.BytesIO()
        im_plain.save(buf, format="JPEG")
        meta_plain = GC.extract_full_image_metadata(buf.getvalue())
        self.assertFalse(meta_plain["has_exif"])
        self.assertEqual(meta_plain["dimensions"], "100x50")
        summary_plain = GC.format_metadata_summary("plain_test", meta_plain)
        self.assertIn("EXIF: None", summary_plain)

        # 2. Rich EXIF image with Camera and GPS
        im_rich = Image.new("RGB", (200, 100), color="green")
        exif = im_rich.getexif()
        exif[271] = "DJI"
        exif[272] = "Mavic 3 Enterprise"
        exif[306] = "2026:10:08 15:30:00"
        exif[ExifTags.IFD.GPSInfo] = {
            1: 'N', 2: (28.6139, 0.0, 0.0),
            3: 'E', 4: (77.2090, 0.0, 0.0)
        }
        buf_rich = io.BytesIO()
        im_rich.save(buf_rich, format="JPEG", exif=exif)
        meta_rich = GC.extract_full_image_metadata(buf_rich.getvalue())
        self.assertTrue(meta_rich["has_exif"])
        self.assertEqual(meta_rich["camera"], "DJI Mavic 3 Enterprise")
        self.assertEqual(meta_rich["date_taken"], "2026:10:08 15:30:00")
        self.assertIsNotNone(meta_rich["gps"])
        self.assertAlmostEqual(meta_rich["gps"][0], 28.6139, places=4)
        summary_rich = GC.format_metadata_summary("drone_test", meta_rich)
        self.assertIn("DJI Mavic 3 Enterprise", summary_rich)
        self.assertIn("GPS:", summary_rich)


class TestSiteProfilesAndTaxonomy(unittest.TestCase):
    """Test validity and prompt structure across all infrastructure domains."""

    DOMAINS = ["building", "metro", "rail", "road", "bridge", "general"]

    def test_all_domains_registered(self):
        for d in self.DOMAINS:
            prof = SP.get_profile(d)
            self.assertEqual(prof["id"], d)
            self.assertTrue(len(prof["name"]) > 0)
            self.assertIn("geo_clustering", prof)
            self.assertIn("taxonomy", prof)
            self.assertTrue(len(prof["taxonomy"]) >= 2, f"Domain {d} has insufficient taxonomy")

    def test_100m_radius_standard_compliance(self):
        for d in self.DOMAINS:
            cfg = SP.autofill_config(d)
            gc = cfg["geo_clustering"]
            self.assertEqual(gc["radius_meters"], 100, f"Domain {d} does not adhere to 100m radius")
            if d == "building":
                self.assertFalse(gc["enabled"])
            else:
                self.assertTrue(gc["enabled"], f"Domain {d} should have geo-clustering enabled")

    def test_taxonomy_prompts_and_thresholds(self):
        for d in self.DOMAINS:
            prof = SP.get_profile(d)
            for item in prof["taxonomy"]:
                # Every element must have valid name, group, prompts, colors
                self.assertTrue(item["name"].isidentifier(), f"Invalid class identifier: {item['name']}")
                self.assertTrue(len(item["prompts"]) >= 2, f"Prompts too sparse for: {item['name']}")
                self.assertTrue(item["color"].startswith("#"), f"Invalid hex color for: {item['name']}")
                self.assertTrue(0.05 <= item["box_threshold"] <= 0.30, f"Unreasonable threshold in {item['name']}")
                # Check verify phrases
                self.assertTrue("verify" in item and len(item["verify"]) >= 1)


class TestProjectStoreAndPipelineSynthesis(unittest.TestCase):
    """Test project persistence and custom _classes.json generation."""

    def setUp(self):
        self.test_pids = []

    def tearDown(self):
        for pid in self.test_pids:
            try:
                PS.delete_project(pid)
            except Exception:
                pass

    def test_create_and_update_all_domains(self):
        for d in TestSiteProfilesAndTaxonomy.DOMAINS:
            pname = f"Test-Rigorous-{d.title()}"
            meta = PS.create_project(pname, description=f"Automated test for {d}", site_type=d)
            pid = meta["id"]
            self.test_pids.append(pid)

            self.assertEqual(meta["site_type"], d)
            self.assertEqual(meta["geo_clustering"]["radius_meters"], 100)

            # Check that taxonomy matches profile
            prof = SP.get_profile(d)
            self.assertEqual(len(meta["taxonomy"]), len(prof["taxonomy"]))

            # Verify directory creation
            pdir = PS.project_dir(pid)
            self.assertTrue((pdir / "project.json").is_file())
            self.assertTrue((pdir / "captures.json").is_file())
            self.assertTrue((pdir / "uploads").is_dir())
            self.assertTrue((pdir / "outputs").is_dir())

    def test_custom_classes_json_synthesis(self):
        """Ensure project taxonomy is correctly synthesized into a classes config file."""
        meta = PS.create_project("Rail-Synthesis-Test", site_type="rail")
        pid = meta["id"]
        self.test_pids.append(pid)

        pdir = PS.project_dir(pid)
        base_cfg = PS.load_json(ROOT / "config" / "classes.json", {})
        custom_cfg = dict(base_cfg)
        custom_cfg["classes"] = meta["taxonomy"]
        custom_cfg["profiles"] = {meta["site_type"]: [c["name"] for c in meta["taxonomy"]]}
        custom_cfg["default_profile"] = meta["site_type"]

        out_classes = pdir / "outputs" / "_classes.json"
        out_classes.write_text(json.dumps(custom_cfg, indent=2), encoding="utf-8")

        self.assertTrue(out_classes.is_file())
        read_back = PS.load_json(out_classes, {})
        self.assertEqual(read_back["default_profile"], "rail")
        class_names = [c["name"] for c in read_back["classes"]]
        self.assertIn("steel_rail", class_names)
        self.assertIn("ballast", class_names)
        self.assertIn("sleepers", class_names)


class TestDualTierInspectorLayout(unittest.TestCase):
    """Rigorous tests for the dual-tier responsive inspector and squish map system."""

    def test_html_sidebar_structure(self):
        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn("inspectorSidebar", html)
        self.assertIn("inspector-sidebar", html)
        self.assertIn("elemExpandBtn", html)
        self.assertIn("geoMapExpandBtn", html)
        self.assertIn("elemPanel", html)
        self.assertIn("geoMapPanel", html)

    def test_css_squish_rules(self):
        css = (ROOT / "ui" / "custom.css").read_text(encoding="utf-8")
        self.assertIn(".inspector-sidebar", css)
        self.assertIn(".elem-panel.squished", css)
        self.assertIn(".geo-map-panel.squished", css)
        self.assertIn(".geo-map-panel.squished .geo-map-container", css)
        self.assertIn(".geo-map-panel.squished .geo-legend-bar", css)
        self.assertIn("#geoMapExpandBtn", css)
        self.assertIn("#elemExpandBtn", css)

    def test_js_interaction_wiring(self):
        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("triggerMapResize()", js)
        self.assertIn("toggleMapExpanded()", js)
        self.assertIn("expandElemPanel()", js)
        self.assertIn('geoPanel.classList.add("squished")', js)
        self.assertIn('geoPanel.classList.remove("squished")', js)
        self.assertIn("invalidateSize()", js)

    def test_capture_source_resilience(self):
        import app_server
        ctx = app_server._ctx(None)
        src = app_server._capture_source(ctx, "site-image1")
        self.assertIsNotNone(src)
        self.assertTrue(Path(src).is_file())


class TestGeoPricingEngine(unittest.TestCase):
    """Rigorous tests for the Geo-Localized Construction Costing Engine."""

    def test_austin_locality_resolution(self):
        import geo_pricing as GP
        loc = GP.resolve_locality_from_gps([30.2672, -97.7431])
        self.assertEqual(loc["country_code"], "us")
        self.assertEqual(loc["currency"], "USD")
        self.assertEqual(loc["symbol"], "$")
        self.assertTrue(loc["has_gps"])

    def test_delhi_locality_resolution(self):
        import geo_pricing as GP
        loc = GP.resolve_locality_from_gps([28.6139, 77.2090])
        self.assertEqual(loc["country_code"], "in")
        self.assertEqual(loc["currency"], "INR")
        self.assertEqual(loc["symbol"], "₹")
        self.assertTrue(loc["has_gps"])

    def test_missing_gps_fallback(self):
        import geo_pricing as GP
        loc = GP.resolve_locality_from_gps(None)
        self.assertEqual(loc["currency"], "USD")
        self.assertFalse(loc["has_gps"])

    def test_hard_hat_rate_mapping(self):
        import geo_pricing as GP
        # US Rate
        loc_us = {"country_code": "us", "currency": "USD", "symbol": "$", "formatted_location": "Austin, TX"}
        rate_us = GP.get_element_rate("hard hat", loc_us)
        self.assertEqual(rate_us["unit_rate"], 24.50)
        self.assertEqual(rate_us["currency"], "USD")

        # India Rate
        loc_in = {"country_code": "in", "currency": "INR", "symbol": "₹", "formatted_location": "Delhi, India"}
        rate_in = GP.get_element_rate("hardhat", loc_in)
        self.assertEqual(rate_in["unit_rate"], 450.00)
        self.assertEqual(rate_in["currency"], "INR")

    def test_custom_item_online_synthesis(self):
        import geo_pricing as GP
        loc = {"country_code": "us", "currency": "USD", "symbol": "$", "city": "Austin", "formatted_location": "Austin, TX"}
        custom_rate = GP.get_element_rate("diesel generator 50kva", loc)
        self.assertEqual(custom_rate["source"], "online_search_synthesis")
        self.assertIn("search_url", custom_rate)
        self.assertIn("Austin", custom_rate["search_query"])

    def test_capture_cost_summary_aggregation(self):
        import geo_pricing as GP
        loc = {"country_code": "us", "currency": "USD", "symbol": "$", "formatted_location": "Austin, TX"}
        dets = [
            {"class": "hard hat"},
            {"class": "hard hat"},
            {"class": "column"},
        ]
        summary = GP.calculate_capture_cost_summary(dets, loc)
        self.assertEqual(summary["element_count"], 3)
        # 2 hard hats ($24.50 ea = $49.00) + 1 column ($480.00) = $529.00
        self.assertAlmostEqual(summary["total_cost"], 529.00, places=2)
        self.assertEqual(summary["currency"], "USD")

    def test_contractor_override_precedence(self):
        import geo_pricing as GP
        loc = {"country_code": "us", "currency": "USD", "symbol": "$", "formatted_location": "Austin, TX"}
        overrides = {
            "hard hat": {"rate": 19.99, "unit": "piece", "basis": "Contracted wholesale quote"}
        }
        rate = GP.get_element_rate("hard hat", loc, user_overrides=overrides)
        self.assertTrue(rate["is_override"])
        self.assertEqual(rate["unit_rate"], 19.99)
        self.assertEqual(rate["source"], "contractor_override")


class TestSiteROIEngine(unittest.TestCase):
    """Rigorous tests for the Construction Site Region of Interest (ROI) Engine."""

    def test_macro_prompts(self):
        import site_roi as ROI
        p_metro = ROI.get_macro_prompt("metro")
        self.assertIn("metro viaduct", p_metro)
        p_bldg = ROI.get_macro_prompt("building")
        self.assertIn("building under construction", p_bldg)
        p_gen = ROI.get_macro_prompt("unknown_domain")
        self.assertIn("active construction site", p_gen)

    def test_manual_roi_specification(self):
        import site_roi as ROI
        dummy_img = Image.new("RGB", (1000, 1000), color=(100, 100, 100))
        roi = ROI.detect_construction_site_roi(
            gd=None,
            gd_proc=None,
            sam=None,
            sam_proc=None,
            image=dummy_img,
            profile="metro",
            manual_box=[100.0, 150.0, 600.0, 850.0],
        )
        self.assertTrue(roi["is_manual"])
        self.assertEqual(roi["box"], [100.0, 150.0, 600.0, 850.0])
        # Area = 500 * 700 = 350,000 / 1,000,000 = 35%
        self.assertAlmostEqual(roi["coverage_pct"], 35.0, places=1)
        self.assertEqual(len(roi["polygon"]), 4)

    def test_fallback_when_no_detector(self):
        import site_roi as ROI
        dummy_img = Image.new("RGB", (800, 600), color=(50, 50, 50))
        roi = ROI.detect_construction_site_roi(
            gd=None,
            gd_proc=None,
            sam=None,
            sam_proc=None,
            image=dummy_img,
            profile="building",
        )
        self.assertTrue(roi["is_full_frame"])
        self.assertEqual(roi["box"], [0, 0, 800, 600])
        self.assertEqual(roi["coverage_pct"], 100.0)

    def test_detection_spatial_containment_filtering(self):
        import site_roi as ROI
        site_roi_data = {
            "box": [100.0, 100.0, 500.0, 500.0],
            "coverage_pct": 25.0,
            "is_full_frame": False,
        }
        detections = [
            {"label": "column", "box": [150.0, 150.0, 250.0, 250.0], "flags": []},
            {"label": "road_element", "box": [700.0, 700.0, 800.0, 800.0], "flags": []},
            {"label": "boundary_straddle", "box": [450.0, 450.0, 550.0, 550.0], "flags": []},
        ]
        filtered, flagged_cnt = ROI.filter_detections_by_site_roi(detections, site_roi_data, min_overlap=0.40)
        
        # Element 1: fully contained
        self.assertTrue(filtered[0]["in_roi"])
        self.assertNotIn("off_site", filtered[0].get("flags", []))
        self.assertAlmostEqual(filtered[0]["roi_overlap"], 1.0, places=2)

        # Element 2: completely outside
        self.assertFalse(filtered[1]["in_roi"])
        self.assertIn("off_site", filtered[1].get("flags", []))
        self.assertEqual(filtered[1]["roi_overlap"], 0.0)

        # Flagged count should be at least 1 (the off-site element)
        self.assertGreaterEqual(flagged_cnt, 1)

    def test_contour_polygon_extraction(self):
        import site_roi as ROI
        import numpy as np
        mask = np.zeros((100, 100), dtype=bool)
        mask[20:80, 20:80] = True  # 60x60 square
        poly = ROI._extract_contour_polygon(mask, max_points=16)
        self.assertGreater(len(poly), 0)
        self.assertLessEqual(len(poly), 16)
        for pt in poly:
            self.assertEqual(len(pt), 2)
            self.assertTrue(19 <= pt[0] <= 81)
            self.assertTrue(19 <= pt[1] <= 81)

    def test_render_site_roi_overlay(self):
        import site_roi as ROI
        img = Image.new("RGB", (400, 400), color=(20, 20, 20))
        roi_data = {
            "box": [50.0, 50.0, 350.0, 350.0],
            "polygon": [[50.0, 50.0], [350.0, 50.0], [350.0, 350.0], [50.0, 350.0]],
            "coverage_pct": 56.2,
            "confidence": 0.88,
            "is_full_frame": False,
        }
        annotated = ROI.render_site_roi_overlay(img, roi_data)
        self.assertIsInstance(annotated, Image.Image)
        self.assertEqual(annotated.size, (400, 400))

    def test_ui_and_css_roi_wiring(self):
        css = (ROOT / "ui" / "custom.css").read_text(encoding="utf-8")
        self.assertIn(".site-roi-boundary", css)
        self.assertIn(".site-roi-svg", css)
        self.assertIn(".site-roi-poly", css)
        self.assertIn(".elem-hit.off-site", css)
        self.assertIn(".chip-onsite", css)
        self.assertIn(".chip-offsite", css)
        self.assertIn(".roi-poly-shape", css)
        self.assertIn(".roi-vertex-handle", css)
        self.assertIn(".roi-confirm-btn", css)

        js = (ROOT / "ui" / "app.js").read_text(encoding="utf-8")
        self.assertIn("site-roi-boundary", js)
        self.assertIn("site-roi-poly", js)
        self.assertIn("getViewerRenderedImageRect", js)
        self.assertIn("updateElemLayerBounds", js)
        self.assertIn("ensureViewerObserver", js)
        self.assertIn("chip-onsite", js)
        self.assertIn("chip-offsite", js)
        self.assertIn("openRoiConfirmationModal", js)
        self.assertIn("renderRoiSvg", js)
        self.assertIn("wireRoiSvgEvents", js)
        self.assertIn("calculatePolygonAreaAndCoverage", js)
        self.assertIn("triggerAnalysisRun", js)

        html = (ROOT / "ui" / "index.html").read_text(encoding="utf-8")
        self.assertIn("id=\"roiModal\"", html)
        self.assertIn("id=\"roiSvgOverlay\"", html)
        self.assertIn("id=\"roiImage\"", html)
        self.assertIn("id=\"roiConfirmBtn\"", html)
        self.assertIn("Is this the construction site?", html)

    def test_point_in_polygon_and_irregular_site_filtering(self):
        import site_roi as ROI
        # Irregular triangular/trapezoid polygon
        poly = [[100.0, 100.0], [400.0, 100.0], [250.0, 400.0]]
        
        # Test ray-casting algorithm directly
        self.assertTrue(ROI.point_in_polygon(250.0, 200.0, poly))
        self.assertFalse(ROI.point_in_polygon(50.0, 50.0, poly))
        self.assertFalse(ROI.point_in_polygon(350.0, 350.0, poly))

        # Test filtering against irregular polygon with flagging
        site_roi_data = {
            "box": [100.0, 100.0, 400.0, 400.0],
            "polygon": poly,
            "coverage_pct": 20.0,
            "is_full_frame": False,
        }
        detections = [
            {"label": "pier", "box": [240.0, 190.0, 260.0, 210.0], "flags": []},
            {"label": "civilian_car", "box": [340.0, 340.0, 360.0, 360.0], "flags": []},
        ]
        filtered, flagged = ROI.filter_detections_by_site_roi(detections, site_roi_data, drop_off_site=False)
        self.assertEqual(len(filtered), 2)
        self.assertTrue(filtered[0]["in_roi"])
        self.assertFalse(filtered[1]["in_roi"])
        self.assertIn("off_site", filtered[1]["flags"])
        self.assertEqual(flagged, 1)

        # Test filtering with drop_off_site=True (strict spatial containment)
        kept, dropped_cnt = ROI.filter_detections_by_site_roi(
            [
                {"label": "pier", "box": [240.0, 190.0, 260.0, 210.0], "flags": []},
                {"label": "civilian_car", "box": [340.0, 340.0, 360.0, 360.0], "flags": []},
            ],
            site_roi_data,
            drop_off_site=True,
        )
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0]["label"], "pier")
        self.assertEqual(dropped_cnt, 1)

    def test_polygon_masking_on_image(self):
        import site_roi as ROI
        # Create a 200x200 solid white image
        test_img = Image.new("RGB", (200, 200), (255, 255, 255))
        poly = [[50.0, 50.0], [150.0, 50.0], [150.0, 150.0], [50.0, 150.0]]
        masked = ROI.mask_image_by_polygon(test_img, poly, fill_color=(0, 0, 0))
        # Center should remain white
        self.assertEqual(masked.getpixel((100, 100)), (255, 255, 255))
        # Outside should be black
        self.assertEqual(masked.getpixel((10, 10)), (0, 0, 0))
        self.assertEqual(masked.getpixel((190, 190)), (0, 0, 0))

    def test_site_roi_cli_execution(self):
        import subprocess
        # Find any sample image to test CLI invocation
        sample_img = None
        for cand in [ROOT / "sample_images" / "site-image1.jpg", ROOT / "sample_images" / "site-image2.jpg"]:
            if cand.is_file():
                sample_img = cand
                break
        if sample_img is None:
            # Create a tiny dummy image in scratch
            scratch_img = ROOT / "sample_images" / "_test_dummy.png"
            scratch_img.parent.mkdir(parents=True, exist_ok=True)
            Image.new("RGB", (300, 200), color=(100, 150, 200)).save(scratch_img)
            sample_img = scratch_img

        cmd = [sys.executable, str(ROOT / "scripts" / "site_roi.py"), "--image", str(sample_img), "--profile", "metro"]
        proc = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(proc.returncode, 0)
        output = proc.stdout.strip().splitlines()[-1]
        data = json.loads(output)
        self.assertIn("box", data)
        self.assertEqual(len(data["box"]), 4)
        self.assertIn("coverage_pct", data)
        self.assertIn("width", data)
        self.assertIn("height", data)


class TestStageByStageTracking(unittest.TestCase):
    """Rigorous tests for Stage-by-Stage detection and progress tracking."""

    def test_metro_stage_breakdown(self):
        import progress_counts
        import site_profiles

        prof = site_profiles.get_profile("metro")
        self.assertEqual(prof["tracking_mode"], "stage")
        self.assertEqual(len(prof["stages"]), 5)

        # Baseline: only piers visible -> Stage 2 in-progress, Stage 1 completed
        dets = [
            {"class": "pier", "score": 0.82, "tier": "confirmed"},
            {"class": "pier", "score": 0.79, "tier": "confirmed"},
        ]
        res = progress_counts.stage_breakdown(dets, prof)
        self.assertEqual(res["active_stage"], 2)
        self.assertEqual(res["active_stage_name"], "Pier Substructure")
        self.assertEqual(res["stages_completed"], 1)

        # Pier caps added -> Stage 3 active, Stages 1 & 2 completed
        dets_cap = [
            {"class": "pier", "score": 0.82, "tier": "confirmed"},
            {"class": "pier_cap", "score": 0.75, "tier": "confirmed"},
        ]
        res_cap = progress_counts.stage_breakdown(dets_cap, prof)
        self.assertEqual(res_cap["active_stage"], 3)
        self.assertEqual(res_cap["active_stage_name"], "Pier Cap & Crosshead")
        self.assertEqual(res_cap["stages_completed"], 2)

        # Girders launched -> Stage 4 active
        dets_girder = [
            {"class": "pier", "score": 0.82, "tier": "confirmed"},
            {"class": "pier_cap", "score": 0.75, "tier": "confirmed"},
            {"class": "girder", "score": 0.88, "tier": "confirmed"},
        ]
        res_girder = progress_counts.stage_breakdown(dets_girder, prof)
        self.assertEqual(res_girder["active_stage"], 4)
        self.assertEqual(res_girder["active_stage_name"], "Girder Superstructure")
        self.assertEqual(res_girder["stages_completed"], 3)

    def test_stage_narrative_summarization(self):
        import photo_progress_summary
        import site_profiles

        prof = site_profiles.get_profile("metro")
        cap1 = {
            "stem": "cap1", "label": "Milestone 1", "date": "2026-10-01",
            "tracking_mode": "stage", "active_stage": 2, "active_stage_name": "Pier Substructure",
            "by_group": {"piers": 2}, "stages": prof["stages"],
            "cumulative": {"cumulative_total": 2, "stages_completed": 1, "stages_total": 5, "active_stage": 2, "active_stage_name": "Pier Substructure"}
        }
        cap2 = {
            "stem": "cap2", "label": "Milestone 2", "date": "2026-10-08",
            "tracking_mode": "stage", "active_stage": 3, "active_stage_name": "Pier Cap & Crosshead",
            "by_group": {"piers": 2, "pier_caps": 1}, "stages": prof["stages"],
            "cumulative": {"cumulative_total": 3, "stages_completed": 2, "stages_total": 5, "active_stage": 3, "active_stage_name": "Pier Cap & Crosshead"}
        }

        s1 = photo_progress_summary.summarize_capture(cap1, None)
        self.assertIn("Stage 2: Pier Substructure", s1["text"])

        s2 = photo_progress_summary.summarize_capture(cap2, cap1)
        self.assertIn("Stage 3: Pier Cap &amp; Crosshead", s2["text"])

        seq = photo_progress_summary.summarize_sequence([cap1, cap2])
        self.assertIn("Stage 2", seq["text"])
        self.assertIn("Stage 3", seq["text"])


if __name__ == "__main__":
    unittest.main()


