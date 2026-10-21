"""Construction Site Region of Interest (ROI) Discovery and Spatial Containment Gating.

Identifies the physical construction site perimeter (metro viaduct corridor,
building site, bridge work zone) via Grounding DINO + SAM 2 macro segmentation or
user-defined geofence, and filters out surrounding civilian elements (public roads,
off-site buildings, utility poles, trees).
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    import torch
    torch.set_grad_enabled(False)
except Exception:
    pass

# Macro prompts by project domain to discover the active construction footprint
SITE_MACRO_PROMPTS = {
    "metro": [
        "viaduct",
        "metro viaduct",
        "concrete viaduct span",
        "bridge girder",
        "elevated railway viaduct",
        "concrete pier",
        "pier cap",
        "viaduct pier",
        "concrete bridge structure under construction",
    ],
    "structure": [
        "building under construction",
        "concrete building frame under construction",
        "structural work zone",
        "concrete building structure under construction",
    ],
    "building": [
        "building under construction",
        "concrete building structure under construction",
        "reinforced concrete construction work zone",
        "excavation construction work zone",
    ],
    "general": [
        "structure under construction",
        "civil engineering construction project",
        "concrete structure under construction",
        "construction work zone",
    ],
}


def get_macro_prompt(profile: str = "general") -> str:
    """Return consolidated text prompt for macro construction site identification."""
    p_key = str(profile or "general").lower()
    prompts = SITE_MACRO_PROMPTS.get(p_key, SITE_MACRO_PROMPTS["general"])
    return " . ".join(prompts)


def point_in_polygon(x: float, y: float, poly: List[List[float]]) -> bool:
    """Ray casting algorithm to determine if point (x, y) is inside poly."""
    n = len(poly)
    if n < 3:
        return False
    inside = False
    p1x, p1y = poly[0]
    for i in range(1, n + 1):
        p2x, p2y = poly[i % n]
        if y > min(p1y, p2y):
            if y <= max(p1y, p2y):
                if x <= max(p1x, p2x):
                    if p1y != p2y:
                        xinters = (y - p1y) * (p2x - p1x) / (p2y - p1y) + p1x
                    if p1x == p2x or x <= xinters:
                        inside = not inside
        p1x, p1y = p2x, p2y
    return inside


def _rdp_simplify(points: np.ndarray, epsilon: float) -> np.ndarray:
    """Ramer-Douglas-Peucker polygon simplification in 2D."""
    if len(points) < 3:
        return points
    s, e = points[0], points[-1]
    denom = float(np.hypot(e[0] - s[0], e[1] - s[1]))
    if denom < 1e-6:
        dists = np.hypot(points[:, 0] - s[0], points[:, 1] - s[1])
    else:
        dists = np.abs((e[0] - s[0]) * (s[1] - points[:, 1]) - (s[0] - points[:, 0]) * (e[1] - s[1])) / denom
    idx = int(np.argmax(dists))
    max_dist = dists[idx]

    if max_dist > epsilon:
        left = _rdp_simplify(points[:idx + 1], epsilon)
        right = _rdp_simplify(points[idx:], epsilon)
        return np.vstack([left[:-1], right])
    return np.array([points[0], points[-1]])


def convex_hull_2d(pts: List[List[float]]) -> List[List[float]]:
    """Monotone chain 2D convex hull algorithm for tight geometric corridor boundaries."""
    unique_pts = sorted(set((round(float(p[0]), 1), round(float(p[1]), 1)) for p in pts))
    if len(unique_pts) <= 2:
        return [list(p) for p in unique_pts]

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower = []
    for p in unique_pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)

    upper = []
    for p in reversed(unique_pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)

    hull = lower[:-1] + upper[:-1]
    return [list(p) for p in hull]


def _extract_contour_polygon(mask: np.ndarray, max_points: int = 48) -> List[List[float]]:
    """Extract a tight, pixel-accurate boundary contour polygon from a binary mask.

    Uses Moore-Neighbor outer perimeter tracing and simplifies with 2D RDP to
    hug the physical construction contours, curves, and angles down to the pixel level.
    """
    if mask is None or not mask.any():
        return []
    try:
        h, w = mask.shape[:2]
        padded = np.pad(mask.astype(bool), 1, mode="constant", constant_values=False)
        ys, xs = np.nonzero(padded)
        if len(ys) == 0:
            return []

        # Start at topmost, leftmost True pixel
        start_y, start_x = int(ys[0]), int(xs[0])
        dirs = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]

        curr_y, curr_x = start_y, start_x
        back_dir = 6  # entered from West
        contour = []
        max_steps = (h + w) * 6
        steps = 0

        while steps < max_steps:
            contour.append((curr_x - 1, curr_y - 1))
            found = False
            for i in range(8):
                d_idx = (back_dir + 1 + i) % 8
                ny = curr_y + dirs[d_idx][0]
                nx = curr_x + dirs[d_idx][1]
                if 0 <= ny < padded.shape[0] and 0 <= nx < padded.shape[1] and padded[ny, nx]:
                    curr_y, curr_x = ny, nx
                    back_dir = (d_idx + 4) % 8
                    found = True
                    break
            if not found or (curr_y == start_y and curr_x == start_x and len(contour) > 2):
                break
            steps += 1

        if len(contour) < 3:
            return []

        pts = np.array(contour, dtype=float)
        eps = max(1.5, max(w, h) * 0.007)
        simp = _rdp_simplify(pts, eps)

        if len(simp) > max_points:
            idx = np.round(np.linspace(0, len(simp) - 1, max_points)).astype(int)
            simp = simp[idx]

        return [[round(float(p[0]), 1), round(float(p[1]), 1)] for p in simp]
    except Exception:
        return []


def detect_construction_site_roi(
    gd,
    gd_proc,
    sam,
    sam_proc,
    image: Image.Image,
    profile: str = "general",
    manual_box: Optional[List[float]] = None,
    manual_polygon: Optional[List[List[float]]] = None,
    box_threshold: float = 0.14,
    text_threshold: float = 0.12,
    max_side: int = 1024,
) -> Dict[str, Any]:
    """Discover or validate the physical construction site boundary and mask.

    Returns:
      {
        "box": [x1, y1, x2, y2], # Full image coordinates
        "polygon": [[x, y], ...], # Boundary polygon
        "coverage_pct": float, # Percentage of frame in work zone
        "confidence": float,
        "is_manual": bool,
        "is_full_frame": bool,
        "mask": np.ndarray (bool), # Binary mask at compact seg_scale
        "seg_scale": float,
      }
    """
    w, h = image.size
    full_frame_box = [0.0, 0.0, float(w), float(h)]

    # 1. User manual override (if provided in project captures or UI)
    if (manual_box and len(manual_box) >= 4) or (manual_polygon and len(manual_polygon) >= 3):
        if manual_box and len(manual_box) >= 4:
            bx1, by1, bx2, by2 = [float(v) for v in manual_box[:4]]
        elif manual_polygon:
            xs = [p[0] for p in manual_polygon]
            ys = [p[1] for p in manual_polygon]
            bx1, by1, bx2, by2 = min(xs), min(ys), max(xs), max(ys)
        else:
            bx1, by1, bx2, by2 = 0.0, 0.0, float(w), float(h)
        # Clamp to bounds
        bx1 = max(0.0, min(float(w - 1), bx1))
        by1 = max(0.0, min(float(h - 1), by1))
        bx2 = max(bx1 + 10.0, min(float(w), bx2))
        by2 = max(by1 + 10.0, min(float(h), by2))
        poly = manual_polygon if (manual_polygon and len(manual_polygon) >= 3) else [[bx1, by1], [bx2, by1], [bx2, by2], [bx1, by2]]
        # Compute coverage
        if manual_polygon and len(manual_polygon) >= 3:
            poly_area = 0.0
            n = len(poly)
            for i in range(n):
                j = (i + 1) % n
                poly_area += poly[i][0] * poly[j][1]
                poly_area -= poly[j][0] * poly[i][1]
            cov = (abs(poly_area) * 0.5 / float(w * h)) * 100.0
        else:
            box_area = (bx2 - bx1) * (by2 - by1)
            cov = (box_area / float(w * h)) * 100.0
        return {
            "box": [round(bx1, 1), round(by1, 1), round(bx2, 1), round(by2, 1)],
            "polygon": poly,
            "coverage_pct": round(cov, 1),
            "confidence": 1.0,
            "is_manual": True,
            "is_full_frame": False,
            "mask": None,
            "seg_scale": 1.0,
        }

    # 2. Resize image for fast macro detection pass
    scale = 1.0
    if max(w, h) > max_side:
        scale = max_side / float(max(w, h))
        dw, dh = max(1, int(round(w * scale))), max(1, int(round(h * scale)))
        small_img = image.resize((dw, dh), Image.BILINEAR)
    else:
        small_img = image

    # 3. Macro Grounding DINO detection
    raw_dets = []
    if gd is not None and gd_proc is not None:
        try:
            macro_text = get_macro_prompt(profile)
            try:
                from pipeline import detect
            except ImportError:
                from scripts.pipeline import detect
            raw_dets = detect(gd, gd_proc, small_img, macro_text, box_threshold, text_threshold)
        except Exception:
            raw_dets = []

    # Filter to candidate site boxes
    scale_inv = 1.0 / scale
    candidate_boxes = []
    top_score = 0.0

    for box, score, label in raw_dets:
        # Scale back to original coordinates
        bx1, by1, bx2, by2 = [v * scale_inv for v in box]
        bw, bh = bx2 - bx1, by2 - by1
        area_frac = (bw * bh) / float(w * h)
        # Avoid full-screen scene containers (>85% of frame) and tiny specks (<0.5%)
        if 0.005 <= area_frac <= 0.85:
            candidate_boxes.append(([bx1, by1, bx2, by2], score))
            if score > top_score:
                top_score = float(score)

    if not candidate_boxes:
        for box, score, label in raw_dets:
            bx1, by1, bx2, by2 = [v * scale_inv for v in box]
            bw, bh = bx2 - bx1, by2 - by1
            area_frac = (bw * bh) / float(w * h)
            if area_frac <= 0.95:
                candidate_boxes.append(([bx1, by1, bx2, by2], score))
                if score > top_score:
                    top_score = float(score)

    if not candidate_boxes:
        # Fall back to full frame if no distinctive site envelope detected
        return {
            "box": full_frame_box,
            "polygon": [[0.0, 0.0], [float(w), 0.0], [float(w), float(h)], [0.0, float(h)]],
            "coverage_pct": 100.0,
            "confidence": 0.5,
            "is_manual": False,
            "is_full_frame": True,
            "mask": None,
            "seg_scale": scale,
        }

    # Compute bounding union envelope across all detected site regions
    # (keeps corridors/linear viaduct segments contiguous)
    all_x1 = min(b[0][0] for b in candidate_boxes)
    all_y1 = min(b[0][1] for b in candidate_boxes)
    all_x2 = max(b[0][2] for b in candidate_boxes)
    all_y2 = max(b[0][3] for b in candidate_boxes)

    # Add 5% context padding around site boundary
    pad_x = (all_x2 - all_x1) * 0.05
    pad_y = (all_y2 - all_y1) * 0.05
    site_x1 = max(0.0, all_x1 - pad_x)
    site_y1 = max(0.0, all_y1 - pad_y)
    site_x2 = min(float(w), all_x2 + pad_x)
    site_y2 = min(float(h), all_y2 + pad_y)

    site_box = [round(site_x1, 1), round(site_y1, 1), round(site_x2, 1), round(site_y2, 1)]
    box_area = (site_x2 - site_x1) * (site_y2 - site_y1)
    cov_pct = (box_area / float(w * h)) * 100.0

    # Build geometric corridor polygon from candidate element bounds
    cand_pts = []
    for b, _sc in candidate_boxes:
        bx1, by1, bx2, by2 = b
        cand_pts.extend([[bx1, by1], [bx2, by1], [bx2, by2], [bx1, by2]])
    hull_poly = convex_hull_2d(cand_pts)
    poly = hull_poly if (hull_poly and len(hull_poly) >= 3) else [
        [site_x1, site_y1],
        [site_x2, site_y1],
        [site_x2, site_y2],
        [site_x1, site_y2],
    ]

    # 4. Generate fine pixel segmentation mask using SAM 2 if available
    roi_mask = None
    if sam is not None and sam_proc is not None:
        try:
            try:
                from pipeline import segment
            except ImportError:
                from scripts.pipeline import segment
            from PIL import ImageFilter
            # Segment individual candidate structural zones
            # (Note: we deliberately omit the union bounding box so SAM2 segments
            # only the actual structural corridor rather than filling the entire rectangular extent)
            sam_boxes = [[b[0][0] * scale, b[0][1] * scale, b[0][2] * scale, b[0][3] * scale] for b in candidate_boxes[:12]]
            sam_res = segment(sam, sam_proc, small_img, sam_boxes, multimask=False)
            if sam_res:
                combined_mask = np.any([r[0] for r in sam_res], axis=0)
                mask_pimg = Image.fromarray((combined_mask.astype(np.uint8) * 255))
                opened = mask_pimg.filter(ImageFilter.MinFilter(5)).filter(ImageFilter.MaxFilter(5))
                closed = opened.filter(ImageFilter.MaxFilter(7)).filter(ImageFilter.MinFilter(7))
                roi_mask = np.asarray(closed) > 128
                if not roi_mask.any():
                    roi_mask = combined_mask
                pts_small = _extract_contour_polygon(roi_mask, max_points=28)
                if pts_small and len(pts_small) >= 3:
                    sam_poly = [[round(px * scale_inv, 1), round(py * scale_inv, 1)] for px, py in pts_small]
                    # Calculate SAM polygon area
                    sam_area = 0.0
                    n_sp = len(sam_poly)
                    for i in range(n_sp):
                        j = (i + 1) % n_sp
                        sam_area += sam_poly[i][0] * sam_poly[j][1] - sam_poly[j][0] * sam_poly[i][1]
                    sam_cov = (abs(sam_area) * 0.5 / float(w * h)) * 100.0
                    # Only accept SAM contour if it encompasses a substantial portion of the corridor
                    if sam_cov >= 0.20 * cov_pct and sam_cov >= 5.0:
                        poly = sam_poly
        except Exception:
            roi_mask = None

    # Compute actual polygon coverage percentage
    poly_area = 0.0
    n_p = len(poly)
    for i in range(n_p):
        j = (i + 1) % n_p
        poly_area += poly[i][0] * poly[j][1] - poly[j][0] * poly[i][1]
    poly_cov = (abs(poly_area) * 0.5 / float(w * h)) * 100.0
    if poly_cov > 0.5:
        cov_pct = poly_cov

    is_full = cov_pct > 95.0

    return {
        "box": site_box,
        "polygon": poly,
        "coverage_pct": round(cov_pct, 1),
        "confidence": round(top_score, 3),
        "is_manual": False,
        "is_full_frame": is_full,
        "mask": roi_mask,
        "seg_scale": scale,
    }


def mask_image_by_polygon(
    image: Image.Image,
    polygon: List[List[float]],
    blur_outside: bool = True,
    feather_radius: int = 15,
) -> Image.Image:
    """Softly mask/suppress image pixels outside the given polygon curve.
    
    Instead of hard pitch-black fill (which creates harsh artificial edges that degrade
    neural network feature embeddings), this blends the background into a heavily blurred,
    dimmed vignette while preserving smooth natural lighting and continuity.
    """
    if not polygon or len(polygon) < 3:
        return image
    w, h = image.size
    
    # 1. Create binary mask of the user-drawn curve
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    pts = [(float(p[0]), float(p[1])) for p in polygon]
    draw.polygon(pts, fill=255)

    # 2. Feather the mask boundary smoothly (smooth sigmoid-like curve transition)
    from PIL import ImageFilter, ImageEnhance
    feathered_mask = mask.filter(ImageFilter.GaussianBlur(radius=feather_radius))

    if blur_outside:
        # Background: heavily blurred and desaturated + dimmed to remove distracting adjacent sites
        bg = image.filter(ImageFilter.GaussianBlur(radius=28))
        bg = ImageEnhance.Brightness(bg).enhance(0.35)
        bg = ImageEnhance.Color(bg).enhance(0.2)
        # Composite: sharp focal site inside curve, smooth dimmed defocus outside
        return Image.composite(image, bg, feathered_mask)
    else:
        # Neutral neutral-grey soft vignette
        neutral_bg = Image.new(image.mode, (w, h), (35, 35, 35))
        return Image.composite(image, neutral_bg, feathered_mask)


def filter_detections_by_site_roi(
    detections: List[Dict[str, Any]],
    site_roi: Dict[str, Any],
    min_overlap: float = 0.40,
    drop_off_site: bool = False,
) -> Tuple[List[Dict[str, Any]], int]:
    """Filter detections against construction site ROI.

    Detections outside the site boundary are flagged as 'off_site'.
    If drop_off_site is True, detections outside the boundary are completely removed.
    Returns (updated_detections, num_dropped_or_flagged).
    """
    if not site_roi or site_roi.get("is_full_frame"):
        for d in detections:
            d["in_roi"] = True
            d["roi_overlap"] = 1.0
        return detections, 0

    site_box = site_roi.get("box") or [0, 0, 0, 0]
    sx1, sy1, sx2, sy2 = site_box
    site_area = max(1.0, (sx2 - sx1) * (sy2 - sy1))
    site_mask = site_roi.get("mask")
    seg_scale = float(site_roi.get("seg_scale") or 1.0)
    poly = site_roi.get("polygon") or []

    off_site_count = 0
    kept: List[Dict[str, Any]] = []

    for d in detections:
        box_coords = d.get("box_xyxy") or d.get("box") or [0, 0, 0, 0]
        bx1, by1, bx2, by2 = box_coords
        bw = max(1.0, bx2 - bx1)
        bh = max(1.0, by2 - by1)
        b_area = bw * bh
        cx = (bx1 + bx2) / 2.0
        cy = (by1 + by2) / 2.0

        # 1. Compute intersection area with site bounding box
        ix1 = max(sx1, bx1)
        iy1 = max(sy1, by1)
        ix2 = min(sx2, bx2)
        iy2 = min(sy2, by2)
        iw = max(0.0, ix2 - ix1)
        ih = max(0.0, iy2 - iy1)
        inter_area = iw * ih
        overlap_frac = inter_area / b_area

        # 2. Check mask if pixel-level segmentation mask exists
        inside_mask = True
        if site_mask is not None:
            mx = int(round(cx * seg_scale))
            my = int(round(cy * seg_scale))
            mh, mw = site_mask.shape[:2]
            if 0 <= my < mh and 0 <= mx < mw:
                inside_mask = bool(site_mask[my, mx])
            else:
                inside_mask = False

        # 3. Check polygon containment if custom contour polygon exists
        inside_poly = True
        poly_vertex_inside = False
        if len(poly) >= 3:
            inside_poly = point_in_polygon(cx, cy, poly)
            # Also test corner points to prevent dropping elements whose center is slightly near the drawn edge
            if not inside_poly:
                corners = [[bx1, by1], [bx2, by1], [bx2, by2], [bx1, by2]]
                poly_vertex_inside = any(point_in_polygon(cpt[0], cpt[1], poly) for cpt in corners)

        # Criteria: Box must have overlap with site and be located within boundary
        center_in_box = (sx1 <= cx <= sx2) and (sy1 <= cy <= sy2)
        in_site = (overlap_frac >= min_overlap) and (center_in_box or inside_mask or poly_vertex_inside) and (inside_poly or poly_vertex_inside or overlap_frac >= 0.50)

        d["in_roi"] = in_site
        d["roi_overlap"] = round(overlap_frac, 2)

        if not in_site:
            off_site_count += 1
            d.setdefault("flags", []).append("off_site")
            if not drop_off_site:
                kept.append(d)
        else:
            kept.append(d)

    return kept, off_site_count


def render_site_roi_overlay(
    image: Image.Image,
    site_roi: Dict[str, Any],
    border_color: Tuple[int, int, int] = (255, 179, 0),  # Construction Amber
    border_width: int = 3,
) -> Image.Image:
    """Draw a clean, dashed work zone perimeter boundary onto the image."""
    if not site_roi or site_roi.get("is_full_frame"):
        return image

    canvas = image.convert("RGBA")
    draw = ImageDraw.Draw(canvas)
    poly = site_roi.get("polygon") or []

    if len(poly) >= 3:
        # Draw translucent polygon fill
        overlay = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
        ov_draw = ImageDraw.Draw(overlay)
        pts = [(pt[0], pt[1]) for pt in poly]
        ov_draw.polygon(pts, fill=border_color + (25,))  # Subtle 10% amber tint
        canvas = Image.alpha_composite(canvas, overlay)
        draw = ImageDraw.Draw(canvas)

        # Draw perimeter lines
        for i in range(len(pts)):
            p1 = pts[i]
            p2 = pts[(i + 1) % len(pts)]
            draw.line([p1, p2], fill=border_color + (240,), width=border_width)
    else:
        # Box fallback
        bx1, by1, bx2, by2 = site_roi.get("box", [0, 0, 0, 0])
        draw.rectangle([bx1, by1, bx2, by2], outline=border_color + (240,), width=border_width)

    # Draw small label badge at top-left of site
    bx1, by1 = (site_roi.get("box") or [10, 10])[:2]
    badge_text = f"ACTIVE CONSTRUCTION ZONE ({site_roi.get('coverage_pct', 0)} frame)"
    draw.rectangle([bx1, max(0, by1 - 22), bx1 + 280, max(22, by1)], fill=(20, 20, 20, 220))
    draw.text((bx1 + 8, max(2, by1 - 18)), badge_text, fill=border_color + (255,))

    return canvas.convert("RGB")


def main() -> int:
    import argparse
    import os
    import sys
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except Exception:
        pass

    ROOT = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(ROOT / "scripts"))

    ap = argparse.ArgumentParser(description="Propose construction site ROI")
    ap.add_argument("--image", required=True, help="Path to input image")
    ap.add_argument("--out", default=None, help="Path to write ROI JSON")
    ap.add_argument("--profile", default="general", help="Site domain profile")
    ap.add_argument("--device", default=None, help="Inference device")
    args = ap.parse_args()

    img_path = Path(args.image)
    if not img_path.is_file():
        print(f"Image not found: {args.image}", file=sys.stderr)
        return 1

    img = Image.open(img_path).convert("RGB")
    w, h = img.size

    roi_data = None
    try:
        import runtime_env as RT
        dev = args.device or RT.device()
        os.environ.setdefault("HF_HOME", str(ROOT / "models"))
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
        gd_id = "IDEA-Research/grounding-dino-tiny"
        gd_proc = AutoProcessor.from_pretrained(gd_id)
        gd = AutoModelForZeroShotObjectDetection.from_pretrained(gd_id).to(dev).eval()
        sam, sam_proc = None, None
        try:
            from transformers import Sam2Model, Sam2Processor
            sam_id = "facebook/sam2.1-hiera-tiny"
            sam_proc = Sam2Processor.from_pretrained(sam_id)
            sam = Sam2Model.from_pretrained(sam_id).to(dev).eval()
        except Exception:
            sam, sam_proc = None, None
        roi_data = detect_construction_site_roi(gd, gd_proc, sam, sam_proc, img, profile=args.profile)
    except Exception:
        roi_data = None

    if not roi_data or (roi_data.get("is_full_frame") and len(roi_data.get("polygon", [])) <= 4):
        # Default proposed box: 80% focus frame of the image
        bx1, by1 = round(w * 0.05, 1), round(h * 0.05, 1)
        bx2, by2 = round(w * 0.95, 1), round(h * 0.95, 1)
        roi_data = {
            "box": [bx1, by1, bx2, by2],
            "polygon": [[bx1, by1], [bx2, by1], [bx2, by2], [bx1, by2]],
            "coverage_pct": 81.0,
            "confidence": 0.8,
            "is_manual": False,
            "is_full_frame": False,
        }

    roi_data.pop("mask", None)
    roi_data["width"] = w
    roi_data["height"] = h

    if args.out:
        out_p = Path(args.out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        out_p.write_text(json.dumps(roi_data, indent=2), encoding="utf-8")

    print(json.dumps(roi_data))
    return 0


if __name__ == "__main__":
    main()

