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
    torch.set_num_threads(min(os.cpu_count() or 8, 12))
except Exception:
    pass

# Physical structure macro prompts: Comprehensive prompts covering all physical site elements
SITE_MACRO_PROMPTS = {
    "metro": [
        "concrete metro pier column",
        "viaduct pier cap beam",
        "precast concrete viaduct girder",
        "blue metal construction site barricades",
        "excavation pit trench with sheet piles",
        "concrete construction pier footing",
    ],
    "structure": [
        "concrete building frame",
        "structural floor slab",
        "reinforced concrete column",
        "concrete shear wall",
        "construction crane",
        "scaffolding staging",
        "construction site perimeter fence",
    ],
    "building": [
        "concrete building frame",
        "structural floor slab",
        "reinforced concrete column",
        "concrete shear wall",
        "construction crane",
        "scaffolding staging",
        "construction site perimeter fence",
    ],
    "bridge": [
        "bridge pier column",
        "pier cap crosshead",
        "bridge girder beam span",
        "bridge deck plinth",
        "construction barricade",
        "crane staging",
    ],
    "general": [
        "concrete building frame",
        "concrete column",
        "structural girder beam",
        "construction barricade",
        "construction staging crane",
        "active work zone",
    ],
}

SITE_VERIFY_TAXONOMY = {
    "metro": {
        "positives": {
            "pier": [
                "a photo of a concrete pier pillar shaft",
                "a vertical cylindrical concrete bridge column",
                "concrete metro viaduct pier column",
            ],
            "pier_cap": [
                "a photo of a concrete hammerhead pier cap",
                "a viaduct pier cap crosshead beam",
            ],
            "girder": [
                "a photo of a horizontal concrete viaduct girder span",
                "precast concrete segmental bridge girder",
            ],
            "barricade": [
                "a photo of blue tin construction site barricade sheets",
                "construction perimeter safety fence barricades",
            ],
            "trench": [
                "an active construction excavation pit or trench",
                "construction site foundation work",
            ],
        },
        "distractors": [
            "a shopping mall building facade, storefront, or commercial plaza",
            "a large billboard advertisement sign or poster on a building",
            "a photo of a city public transit bus on the road",
            "a photo of a passenger car, taxi, auto-rickshaw, or motorcycle in traffic",
            "an open paved asphalt road with traffic lanes and moving vehicles",
            "residential buildings, houses, and rooftop terraces",
            "green tree canopies and foliage",
            "the open blue sky",
        ],
    },
    "building": {
        "positives": {
            "column": ["a photo of a concrete column", "reinforced concrete pillar"],
            "wall": ["a photo of a concrete wall", "brick masonry wall under construction"],
            "slab": ["a photo of a structural concrete floor slab or ceiling"],
            "scaffolding": ["a photo of construction scaffolding staging"],
            "crane": ["a photo of a tower crane or mobile construction crane"],
            "barricade": ["a photo of construction site fencing or barricades"],
        },
        "distractors": [
            "a photo of a finished commercial building or storefront outside site",
            "a photo of a parked civilian car or street traffic",
            "a photo of an open paved street road",
            "a photo of green trees or foliage",
            "a photo of the open blue sky",
        ],
    },
}


def get_macro_prompt(profile: str = "general") -> str:
    """Return consolidated text prompt for macro construction site identification."""
    p_key = str(profile or "general").lower()
    prompts = SITE_MACRO_PROMPTS.get(p_key, SITE_MACRO_PROMPTS["general"])
    return " . ".join(prompts)


def get_verify_taxonomy(profile: str = "general") -> Dict[str, Any]:
    """Return positive and distractor verification captions for the given profile."""
    p_key = str(profile or "general").lower()
    return SITE_VERIFY_TAXONOMY.get(p_key, SITE_VERIFY_TAXONOMY["metro"])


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
    verifier=None,
    manual_box: Optional[List[float]] = None,
    manual_polygon: Optional[List[List[float]]] = None,
    box_threshold: float = 0.12,
    text_threshold: float = 0.10,
    max_side: int = 768,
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

    scale_inv = 1.0 / scale
    raw_cands = []
    for box, score, label in raw_dets:
        bx1, by1, bx2, by2 = [v * scale_inv for v in box]
        bw, bh = bx2 - bx1, by2 - by1
        area_frac = (bw * bh) / float(w * h)
        if 0.0008 <= area_frac <= 0.85 and (bw / w) < 0.95 and (bh / h) < 0.95:
            raw_cands.append({"box": [bx1, by1, bx2, by2], "score": float(score), "label": label})

    # 4. Robust SigLIP2 Verification against Distractors (Buses, Cars, Roadside Shops, Asphalt)
    verified_cands = []
    if verifier is not None and raw_cands:
        try:
            tax = get_verify_taxonomy(profile)
            pos_dict = tax.get("positives", {})
            distractors = tax.get("distractors", [])
            
            labels = []
            owner = []
            for k, caps in pos_dict.items():
                for c in caps:
                    labels.append(c)
                    owner.append(k)
            for d in distractors:
                labels.append(d)
                owner.append("DISTRACTOR")
                
            crops = [image.crop(c["box"]) for c in raw_cands]
            probs = verifier.score_crops(crops, labels)
            
            for i, c in enumerate(raw_cands):
                scs = probs[i]
                pos_sc = max(scs[j] for j, o in enumerate(owner) if o != "DISTRACTOR")
                neg_sc = max(scs[j] for j, o in enumerate(owner) if o == "DISTRACTOR")
                best_idx = int(scs.argmax())
                best_own = owner[best_idx]
                
                # Strict zero-tolerance: Drop if distractor or positive signal is weak
                if best_own == "DISTRACTOR":
                    continue
                if pos_sc < 0.35 or pos_sc < (neg_sc + 0.10):
                    continue
                c["best_own"] = best_own
                c["pos_sc"] = float(pos_sc)
                c["neg_sc"] = float(neg_sc)
                verified_cands.append(c)
        except Exception as exc:
            print(f"[site_roi] SigLIP2 verification fallback: {exc}", file=sys.stderr)
            verified_cands = raw_cands
    else:
        verified_cands = raw_cands

    if not verified_cands:
        return {
            "box": [0.0, 0.0, float(w), float(h)],
            "polygon": [],
            "coverage_pct": 0.0,
            "confidence": 0.0,
            "is_manual": False,
            "is_full_frame": False,
            "mask": None,
            "seg_scale": scale,
        }

    # Spatial corridor consensus: Drop isolated horizontal outliers (shopping malls, side streets)
    cxs = [(b["box"][0] + b["box"][2]) * 0.5 for b in verified_cands]
    med_x = float(np.median(cxs))
    mad_x = float(np.median([abs(x - med_x) for x in cxs]))
    max_dev = max(w * 0.20, mad_x * 3.0)
    
    corridor_cands = [b for b in verified_cands if abs((b["box"][0] + b["box"][2]) * 0.5 - med_x) <= max_dev]
    if not corridor_cands:
        corridor_cands = verified_cands

    corridor_cands.sort(key=lambda b: -b.get("pos_sc", b["score"]))
    top_cands = corridor_cands[:12]
    all_x1 = float(min(b["box"][0] for b in top_cands))
    all_y1 = float(min(b["box"][1] for b in top_cands))
    all_x2 = float(max(b["box"][2] for b in top_cands))
    all_y2 = float(max(b["box"][3] for b in top_cands))
    site_box = [round(all_x1, 1), round(all_y1, 1), round(all_x2, 1), round(all_y2, 1)]
    top_score = float(max(b.get("pos_sc", b["score"]) for b in top_cands))

    # 5. Generate pixel segmentation mask covering the construction components using SAM 2
    poly = []
    roi_mask = None
    if sam is not None and sam_proc is not None and top_cands:
        try:
            try:
                from pipeline import segment
            except ImportError:
                from scripts.pipeline import segment
            sam_boxes = [[b["box"][0] * scale, b["box"][1] * scale, b["box"][2] * scale, b["box"][3] * scale] for b in top_cands]
            sam_res = segment(sam, sam_proc, small_img, sam_boxes, multimask=False)
            if sam_res:
                masks = [r[0] for r in sam_res]
                combined = np.any(masks, axis=0)
                roi_mask = combined
                
                # Morphological dilation via PyTorch max_pool2d to join contiguous work components
                import torch
                import torch.nn.functional as F
                t_mask = torch.from_numpy(combined.astype(np.float32)).unsqueeze(0).unsqueeze(0)
                dilated_t = F.max_pool2d(t_mask, kernel_size=25, stride=1, padding=12)
                dilated = (dilated_t.squeeze().numpy() > 0.5)
                
                # Extract external contour polygon directly from the dilated mask
                raw_poly = _extract_contour_polygon(dilated, max_points=32)
                if raw_poly and len(raw_poly) >= 3:
                    poly = [[round(float(p[0] * scale_inv), 1), round(float(p[1] * scale_inv), 1)] for p in raw_poly]
        except Exception:
            roi_mask = None

    if not poly or len(poly) < 3:
        # Build envelope from verified corridor candidate boxes only (convex hull)
        box_pts = []
        for b in top_cands:
            bx1, by1, bx2, by2 = b["box"]
            box_pts.extend([[bx1, by1], [bx2, by1], [bx2, by2], [bx1, by2]])
        if box_pts:
            poly = convex_hull_2d(box_pts)
            if len(poly) > 32:
                simp = _rdp_simplify(np.array(poly), max(w, h) * 0.008)
                poly = [[round(float(p[0]), 1), round(float(p[1]), 1)] for p in simp]

    # Compute actual polygon coverage percentage
    cov_pct = 0.0
    if poly and len(poly) >= 3:
        poly_area = 0.0
        n_p = len(poly)
        for i in range(n_p):
            j = (i + 1) % n_p
            poly_area += poly[i][0] * poly[j][1] - poly[j][0] * poly[i][1]
        cov_pct = (abs(poly_area) * 0.5 / float(w * h)) * 100.0

    is_full = cov_pct > 95.0

    return {
        "box": [float(v) for v in site_box],
        "polygon": [[round(float(p[0]), 1), round(float(p[1]), 1)] for p in poly],
        "coverage_pct": round(float(cov_pct), 1),
        "confidence": round(float(top_score), 3),
        "is_manual": False,
        "is_full_frame": bool(is_full),
        "mask": roi_mask,
        "seg_scale": float(scale),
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
        verifier = None
        try:
            from verify import CropVerifier
            v_id = "google/siglip2-base-patch16-224"
            verifier = CropVerifier(v_id, device=dev, batch_size=32)
        except Exception:
            verifier = None
        roi_data = detect_construction_site_roi(
            gd, gd_proc, sam, sam_proc, img, profile=args.profile, verifier=verifier
        )
    except Exception:
        roi_data = None

    if not roi_data or not roi_data.get("polygon"):
        print(f"No distinctive construction site boundary detected for {args.image}", file=sys.stderr)
        return 1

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

