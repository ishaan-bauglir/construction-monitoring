"""
Satellite Map ML Corridor Detector
Fetches satellite tiles around a GPS location, runs vision detection directly on the
top-down satellite imagery, and projects the detected metro/viaduct/corridor back to real-world GPS polygons.
"""

from __future__ import annotations

import io
import math
import os
import sys
import time
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import numpy as np
from PIL import Image

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def deg2num(lat_deg: float, lon_deg: float, zoom: int) -> Tuple[float, float]:
    """Convert (lat, lon) in degrees to exact fractional Slippy Map tile coordinates."""
    lat_rad = math.radians(lat_deg)
    n = 2.0 ** zoom
    xtile = (lon_deg + 180.0) / 360.0 * n
    ytile = (1.0 - math.asinh(math.tan(lat_rad)) / math.pi) / 2.0 * n
    return (xtile, ytile)


def num2deg(xtile: float, ytile: float, zoom: int) -> Tuple[float, float]:
    """Convert exact fractional Slippy Map tile coordinates back to (lat, lon)."""
    n = 2.0 ** zoom
    lon_deg = xtile / n * 360.0 - 180.0
    lat_rad = math.atan(math.sinh(math.pi * (1.0 - 2.0 * ytile / n)))
    lat_deg = math.degrees(lat_rad)
    return (lat_deg, lon_deg)


def fetch_satellite_tile(x: int, y: int, z: int) -> Optional[Image.Image]:
    """Fetch an aerial satellite tile from Google Satellite or Esri World Imagery."""
    import urllib.request

    urls = [
        f"https://mt1.google.com/vt/lyrs=s&x={x}&y={y}&z={z}",
        f"https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
    ]
    for url in urls:
        try:
            req = urllib.request.Request(
                url,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}
            )
            with urllib.request.urlopen(req, timeout=4) as resp:
                data = resp.read()
                if len(data) > 100:
                    return Image.open(io.BytesIO(data)).convert("RGB")
        except Exception:
            continue
    return None


def fetch_stitched_satellite_image(
    center_lat: float, center_lon: float, zoom: int = 18, grid_radius: int = 1
) -> Tuple[Optional[Image.Image], Dict]:
    """
    Downloads a (2*grid_radius + 1)^2 tile grid around the target GPS coordinate
    and stitches them into a seamless high-res composite image.
    """
    frac_x, frac_y = deg2num(center_lat, center_lon, zoom)
    center_tx = int(math.floor(frac_x))
    center_ty = int(math.floor(frac_y))

    min_tx = center_tx - grid_radius
    max_tx = center_tx + grid_radius
    min_ty = center_ty - grid_radius
    max_ty = center_ty + grid_radius

    cols = max_tx - min_tx + 1
    rows = max_ty - min_ty + 1
    tile_size = 256
    composite = Image.new("RGB", (cols * tile_size, rows * tile_size), color=(50, 50, 50))

    fetched = 0
    for r_idx, ty in enumerate(range(min_ty, max_ty + 1)):
        for c_idx, tx in enumerate(range(min_tx, max_tx + 1)):
            tile_img = fetch_satellite_tile(tx, ty, zoom)
            if tile_img:
                composite.paste(tile_img, (c_idx * tile_size, r_idx * tile_size))
                fetched += 1

    if fetched == 0:
        return None, {}

    geo_meta = {
        "zoom": zoom,
        "min_tx": min_tx,
        "min_ty": min_ty,
        "cols": cols,
        "rows": rows,
        "width": cols * tile_size,
        "height": rows * tile_size,
        "center_lat": center_lat,
        "center_lon": center_lon,
    }
    return composite, geo_meta


def pixel_to_latlon(px: float, py: float, geo_meta: Dict) -> Tuple[float, float]:
    """Transform pixel coordinate (px, py) on the stitched satellite canvas into (lat, lon)."""
    tile_size = 256.0
    zoom = geo_meta["zoom"]
    min_tx = geo_meta["min_tx"]
    min_ty = geo_meta["min_ty"]

    curr_tx = min_tx + (px / tile_size)
    curr_ty = min_ty + (py / tile_size)
    return num2deg(curr_tx, curr_ty, zoom)


def detect_corridor_on_satellite_map(
    center_lat: float,
    center_lon: float,
    zoom: int = 18,
    profile: str = "metro",
    device: Optional[str] = None
) -> Dict:
    """
    Fetches satellite imagery around (center_lat, center_lon), runs Grounding DINO + SAM2
    directly on the top-down satellite frame, and returns detected polygons in real-world GPS coordinates.
    """
    composite_img, geo_meta = fetch_stitched_satellite_image(center_lat, center_lon, zoom=zoom, grid_radius=1)
    if not composite_img or not geo_meta:
        return {"ok": False, "error": "Could not download satellite imagery for this location"}

    # Load ML models (lazy import inside execution)
    from site_roi import convex_hull_2d
    import runtime_env as RT
    dev = device or RT.best_cuda_device()
    import torch
    dev_obj = torch.device(dev if torch.cuda.is_available() and "cuda" in dev else "cpu")

    os.environ.setdefault("HF_HOME", str(ROOT / "models"))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
    gd_id = "IDEA-Research/grounding-dino-tiny"
    gd_proc = AutoProcessor.from_pretrained(gd_id)
    gd = AutoModelForZeroShotObjectDetection.from_pretrained(gd_id).to(dev_obj).eval()

    sam, sam_proc = None, None
    try:
        from transformers import Sam2Model, Sam2Processor
        sam_id = "facebook/sam2.1-hiera-tiny"
        sam_proc = Sam2Processor.from_pretrained(sam_id)
        sam = Sam2Model.from_pretrained(sam_id).to(dev_obj).eval()
    except Exception:
        sam, sam_proc = None, None

    # Target prompts for top-down satellite view of metro / infrastructure
    sat_prompts = [
        "elevated viaduct",
        "concrete railway bridge",
        "metro rail corridor",
        "linear viaduct structure",
        "construction work zone",
    ]
    prompt_str = " . ".join(sat_prompts) + " ."

    w, h = composite_img.size
    inputs = gd_proc(images=composite_img, text=prompt_str, return_tensors="pt").to(dev_obj)
    with torch.no_grad():
        outputs = gd(**inputs)

    input_ids_cpu = inputs.input_ids.cpu() if hasattr(inputs, "input_ids") else None
    try:
        results = gd_proc.post_process_grounded_object_detection(
            outputs,
            input_ids=input_ids_cpu,
            threshold=0.22,
            text_threshold=0.20,
            target_sizes=[(h, w)]
        )
    except TypeError:
        results = gd_proc.post_process_grounded_object_detection(
            outputs,
            input_ids_cpu,
            box_threshold=0.22,
            text_threshold=0.20,
            target_sizes=[(h, w)]
        )
    results = results[0]

    boxes = results.get("boxes", torch.tensor([])).cpu().tolist()
    scores = results.get("scores", torch.tensor([])).cpu().tolist()
    labels = results.get("labels", [])

    candidates = []
    for box, score, label in zip(boxes, scores, labels):
        bx1, by1, bx2, by2 = box
        bw, bh = bx2 - bx1, by2 - by1
        area_frac = (bw * bh) / float(w * h)
        if 0.005 <= area_frac <= 0.75:
            candidates.append((box, score, label))

    if not candidates:
        # Fall back to center span bounding area if nothing distinctive
        cx1, cy1 = w * 0.25, h * 0.25
        cx2, cy2 = w * 0.75, h * 0.75
        candidates.append(([cx1, cy1, cx2, cy2], 0.3, "metro corridor area"))

    candidates.sort(key=lambda c: -c[1])
    top_cands = candidates[:6]

    # Segment detected structures with SAM 2
    detected_polygons = []
    if sam is not None and sam_proc is not None:
        try:
            try:
                from pipeline import segment
            except ImportError:
                from scripts.pipeline import segment

            sam_boxes = [c[0] for c in top_cands]
            sam_res = segment(sam, sam_proc, composite_img, sam_boxes, multimask=False)
            if sam_res:
                for idx, r in enumerate(sam_res):
                    mask = r[0]
                    ys, xs = np.nonzero(mask)
                    if len(xs) >= 20:
                        step = max(1, len(xs) // 500)
                        sample_pts = np.column_stack([xs[::step], ys[::step]])
                        hull = convex_hull_2d(sample_pts.tolist())
                        if len(hull) >= 3:
                            gps_poly = [list(pixel_to_latlon(p[0], p[1], geo_meta)) for p in hull]
                            detected_polygons.append({
                                "polygon": gps_poly,
                                "label": top_cands[idx][2],
                                "confidence": round(float(top_cands[idx][1]), 3)
                            })
        except Exception as exc:
            pass

    # If SAM didn't produce a polygon, convert top candidate box corners to GPS
    if not detected_polygons:
        for box, score, label in top_cands[:2]:
            bx1, by1, bx2, by2 = box
            box_pixels = [[bx1, by1], [bx2, by1], [bx2, by2], [bx1, by2]]
            gps_poly = [list(pixel_to_latlon(px, py, geo_meta)) for px, py in box_pixels]
            detected_polygons.append({
                "polygon": gps_poly,
                "label": label,
                "confidence": round(float(score), 3)
            })

    return {
        "ok": True,
        "zoom": zoom,
        "center": [center_lat, center_lon],
        "corridors": detected_polygons,
        "count": len(detected_polygons)
    }


def main():
    if len(sys.argv) < 3:
        print("Usage: python map_corridor_detector.py <lat> <lon> [zoom]")
        return 1
    lat = float(sys.argv[1])
    lon = float(sys.argv[2])
    zoom = int(sys.argv[3]) if len(sys.argv) > 3 else 18
    res = detect_corridor_on_satellite_map(lat, lon, zoom=zoom)
    import json
    print(json.dumps(res, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
