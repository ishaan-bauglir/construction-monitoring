"""Construction Site Region of Interest (ROI) Discovery and Spatial Containment Gating.

Identifies the physical construction site perimeter (metro viaduct corridor,
building site, bridge work zone) via Grounding DINO + SAM 2 macro segmentation or
user-defined geofence, and filters out surrounding civilian elements (public roads,
off-site buildings, utility poles, trees).
"""

from __future__ import annotations

import json
import math
import os
import sys
import traceback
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
        "metro viaduct corridor",
        "metro viaduct",
        "elevated metro viaduct rail track",
        "elevated railway viaduct bridge deck",
        "continuous elevated concrete viaduct trackbed",
        "concrete viaduct girder beam span",
        "concrete metro pier column",
        "viaduct pier cap beam",
        "precast concrete viaduct girder",
        "blue metal construction site barricades",
        "concrete construction pier footing",
    ],
    "structure": [
        "building under construction",
        "concrete building frame",
        "structural floor slab",
        "reinforced concrete column",
        "concrete shear wall",
        "construction crane",
        "scaffolding staging",
        "construction site perimeter fence",
    ],
    "building": [
        "building under construction",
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
    "road": [
        "road highway construction corridor",
        "asphalt pavement wearing course",
        "compacted road subgrade",
        "road embankment fill",
        "concrete road curb barrier",
    ],
    "rail": [
        "railway trackbed corridor",
        "crushed rock track ballast bed",
        "compacted railway subgrade",
        "parallel steel rails and sleepers",
        "catenary electrification mast",
    ],
    "airport": [
        "airport runway pavement tarmac",
        "airfield runway strip",
        "compacted runway subgrade",
        "runway threshold markings",
        "airport taxiway paving",
        "airfield edge lighting fixtures",
    ],
    "car": [
        "car chassis frame",
        "bare vehicle chassis",
        "car body on assembly line",
        "car engine bay",
        "vehicle body panels and doors",
        "car wheel and tire",
        "automotive assembly fixture",
        "vehicle production workstation",
        "car under assembly",
    ],
    "general": [
        "active construction site",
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
                "concrete viaduct bridge girder beam",
            ],
            "deck": [
                "a photo of an elevated railway viaduct deck",
                "elevated metro viaduct rail track and plinth",
                "concrete viaduct deck bridge slab",
                "continuous elevated railway trackbed",
                "rail transit trackbed corridor",
            ],
            "barricade": [
                "a photo of blue tin construction site barricade sheets",
                "construction perimeter safety fence barricades",
            ],
            "footing": [
                "concrete construction pier footing base",
                "pile cap concrete foundation",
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
    "road": {
        "positives": {
            "subgrade": [
                "a photo of compacted road subgrade soil",
                "a photo of dirt roadbed earthwork",
            ],
            "pavement": [
                "a photo of paved asphalt road pavement",
                "a photo of highway asphalt wearing course",
            ],
            "barrier": [
                "a photo of a concrete road curb",
                "a photo of a highway crash guardrail barrier",
            ],
        },
        "distractors": [
            "a shopping mall building facade, storefront, or commercial plaza",
            "a large billboard advertisement sign or poster on a building",
            "residential buildings, houses, and rooftop terraces",
            "green tree canopies and wild foliage outside roadway",
            "the open blue sky",
        ],
    },
    "rail": {
        "positives": {
            "ballast": [
                "a photo of crushed rock railway track ballast",
                "a photo of stone ballast bed",
            ],
            "track": [
                "a photo of parallel steel rail tracks and sleepers",
                "a photo of concrete railway ties and steel rails",
            ],
            "catenary": [
                "a photo of an overhead catenary mast pole",
            ],
        },
        "distractors": [
            "a shopping mall building facade, storefront, or commercial plaza",
            "a photo of passenger cars or buses on city streets",
            "residential buildings, houses, and rooftop terraces",
            "green tree canopies and wild foliage",
            "the open blue sky",
        ],
    },
    "airport": {
        "positives": {
            "runway": [
                "a photo of airport runway pavement tarmac",
                "a photo of concrete airfield runway strip or taxiway",
            ],
            "earthwork": [
                "a photo of airport runway earthwork excavation",
                "compacted airfield subgrade soil",
            ],
            "markings": [
                "a photo of runway threshold markings and painted centerline stripes",
            ],
            "lighting": [
                "a photo of runway edge lighting fixtures",
            ],
        },
        "distractors": [
            "a photo of city streets with dense passenger vehicle traffic",
            "a shopping mall building facade, storefront, or commercial plaza",
            "residential buildings, houses, and rooftop terraces",
            "dense tree canopies and agricultural fields outside airfield",
            "office furniture, desks, and computers",
        ],
    },
    "car": {
        "positives": {
            "chassis": [
                "a photo of a car chassis frame",
                "a bare automotive chassis on assembly line",
                "vehicle body frame on assembly fixture",
            ],
            "powertrain": [
                "a photo of a car engine or motor block",
                "automotive engine bay motor and transmission",
            ],
            "body": [
                "a photo of car doors and painted body panels",
                "vehicle hood and car body shell",
            ],
            "wheels": [
                "a photo of car wheels and tires mounted on hub",
                "automotive wheel rim",
            ],
            "workstation": [
                "a photo of a car assembly bay or vehicle factory floor",
                "automotive manufacturing workstation",
            ],
        },
        "distractors": [
            "a photo of an outdoor landscape with green trees and open sky",
            "a photo of a shopping mall, storefront, or commercial building plaza",
            "a photo of office desks, monitors, and indoor office furniture",
            "a photo of food, plates, cafeteria, or dining tables",
            "a printed paper document, text page, or computer screen",
        ],
    },
}


def get_macro_prompt(profile: str = "general", project_meta: Optional[Dict[str, Any]] = None) -> str:
    """Return consolidated text prompt for macro site/work-zone identification."""
    p_key = str(profile or "general").strip().lower()
    if p_key in ("metro_rail", "metro_viaduct"):
        p_key = "metro"
    elif p_key in ("car_assembly", "car_manufacturing", "automobile", "vehicle"):
        p_key = "car"
    elif p_key in ("airport_runway", "airfield", "runway"):
        p_key = "airport"

    # Extract prompts from project_meta or custom profile taxonomy if present
    tax_prompts: List[str] = []
    if project_meta and isinstance(project_meta, dict):
        tax = project_meta.get("taxonomy") or []
        for item in tax:
            pr = item.get("prompts") or []
            if isinstance(pr, list):
                tax_prompts.extend([p for p in pr if p and len(p) > 2])
            elif isinstance(pr, str) and len(pr) > 2:
                tax_prompts.append(pr)

    if not tax_prompts and p_key not in SITE_MACRO_PROMPTS:
        try:
            import site_profiles as SP
            if p_key in SP.get_all_profiles() or (project_meta and project_meta.get("taxonomy")):
                prof_obj = SP.get_profile(p_key, project_meta=project_meta)
                if prof_obj and prof_obj.get("taxonomy"):
                    for item in prof_obj["taxonomy"]:
                        pr = item.get("prompts") or []
                        if isinstance(pr, list):
                            tax_prompts.extend([p for p in pr if p and len(p) > 2])
                        elif isinstance(pr, str) and len(pr) > 2:
                            tax_prompts.append(pr)
        except Exception:
            pass

    if tax_prompts:
        seen = set()
        unique = []
        for tp in tax_prompts:
            clean = tp.strip()
            if clean.lower() not in seen:
                seen.add(clean.lower())
                unique.append(clean)
        unique.append("active work zone")
        return " . ".join(unique[:10])

    prompts = SITE_MACRO_PROMPTS.get(p_key, SITE_MACRO_PROMPTS["general"])
    return " . ".join(prompts)


def get_verify_taxonomy(profile: str = "general", project_meta: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Return positive and distractor verification captions for the given profile."""
    p_key = str(profile or "general").strip().lower()
    if p_key in ("metro_rail", "metro_viaduct"):
        p_key = "metro"
    elif p_key in ("car_assembly", "car_manufacturing", "automobile", "vehicle"):
        p_key = "car"
    elif p_key in ("airport_runway", "airfield", "runway"):
        p_key = "airport"

    if p_key in SITE_VERIFY_TAXONOMY and not (project_meta and project_meta.get("taxonomy") and p_key == "custom"):
        return SITE_VERIFY_TAXONOMY[p_key]

    # Dynamically construct verification taxonomy for custom profiles
    pos: Dict[str, List[str]] = {}
    tax = []
    if project_meta and isinstance(project_meta, dict):
        tax = project_meta.get("taxonomy") or []

    if not tax:
        try:
            import site_profiles as SP
            prof_obj = SP.get_profile(p_key, project_meta=project_meta)
            if prof_obj and prof_obj.get("taxonomy"):
                tax = prof_obj["taxonomy"]
        except Exception:
            pass

    for taxon in tax:
        t_name = taxon.get("name", "element")
        v_caps = taxon.get("verify")
        if not v_caps or not isinstance(v_caps, list):
            prompts = taxon.get("prompts") or [t_name]
            v_caps = [f"a photo of a {p}" for p in prompts[:2]]
        pos[t_name] = v_caps

    if not pos:
        pos = {"work_zone": ["a photo of the active work area", "a photo of project components"]}

    distractors = [
        "a photo of an irrelevant office interior with desks and computers",
        "a photo of food, plates, or cafeteria dining tables",
        "a photo of open blue sky or empty landscape outside the site",
        "a photo of commercial storefronts or unrelated residential buildings",
        "a printed text document or paper drawing",
    ]
    return {"positives": pos, "distractors": distractors}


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


def _rdp_simplify_pts(pts: List[List[float]], epsilon: float) -> List[List[float]]:
    """Ramer-Douglas-Peucker polygon simplification for 2D points (pure Python + robust)."""
    if len(pts) <= 2:
        return pts
    dmax = 0.0
    idx = 0
    p1, p2 = pts[0], pts[-1]
    dx = p2[0] - p1[0]
    dy = p2[1] - p1[1]
    denom = math.hypot(dx, dy)
    if denom > 1e-6:
        for i in range(1, len(pts) - 1):
            p = pts[i]
            d = abs(dx * (p1[1] - p[1]) - dy * (p1[0] - p[0])) / denom
            if d > dmax:
                idx = i
                dmax = d
    if dmax > epsilon:
        rec1 = _rdp_simplify_pts(pts[:idx + 1], epsilon)
        rec2 = _rdp_simplify_pts(pts[idx:], epsilon)
        return rec1[:-1] + rec2
    else:
        return [p1, p2]


def fit_corridor_ribbon(
    dets: List[Dict[str, Any]],
    w: int,
    h: int,
    margin: float = 45.0,
    num_slices: int = 10,
) -> List[List[float]]:
    """Fit a tight linear or perspective corridor ribbon polygon around active construction elements.

    Uses RANSAC 2D line fitting on candidate centroids with spatial outlier rejection to
    isolate the dominant construction chain (e.g. metro viaduct corridor) and reject
    off-site residential/city distractor detections. Slices longitudinally and smooths
    transverse boundary extents with a safety buffer margin to tightly hug the site.
    """
    if not dets:
        return []
    if len(dets) == 1:
        b = dets[0]["box"]
        return [
            [max(0.0, b[0] - margin), max(0.0, b[1] - margin)],
            [min(float(w), b[2] + margin), max(0.0, b[1] - margin)],
            [min(float(w), b[2] + margin), min(float(h), b[3] + margin)],
            [max(0.0, b[0] - margin), min(float(h), b[3] + margin)],
        ]

    cands = []
    for b in dets:
        box = b["box"]
        cx = (box[0] + box[2]) * 0.5
        cy = (box[1] + box[3]) * 0.5
        sc = float(b.get("pos_sc", b.get("score", 0.5)))
        cands.append({"box": box, "cx": cx, "cy": cy, "sc": sc})

    n = len(cands)
    d_thresh = max(110.0, max(w, h) * 0.075)

    best_inliers = cands
    best_u = (1.0, 0.0)
    best_v = (0.0, 1.0)
    best_score = -1.0

    pairs = []
    for i in range(n):
        for j in range(i + 1, n):
            pairs.append((i, j))
    if len(pairs) > 80:
        import random
        rng = random.Random(42)
        pairs = rng.sample(pairs, 80)

    for i, j in pairs:
        c1, c2 = cands[i], cands[j]
        dx, dy = c2["cx"] - c1["cx"], c2["cy"] - c1["cy"]
        dist = math.hypot(dx, dy)
        if dist < 25.0:
            continue
        ux, uy = dx / dist, dy / dist
        vx, vy = -uy, ux

        inliers = []
        tot_sc = 0.0
        for c in cands:
            d = abs((c["cx"] - c1["cx"]) * vx + (c["cy"] - c1["cy"]) * vy)
            if d <= d_thresh:
                inliers.append(c)
                tot_sc += c["sc"]
        if tot_sc > best_score and len(inliers) >= 2:
            best_score = tot_sc
            best_inliers = inliers
            best_u = (ux, uy)
            best_v = (vx, vy)

    in_cx = sum(c["cx"] for c in best_inliers) / len(best_inliers)
    in_cy = sum(c["cy"] for c in best_inliers) / len(best_inliers)
    ux, uy = best_u
    vx, vy = best_v

    # Project inlier box corners
    proj_pts = []
    for c in best_inliers:
        bx1, by1, bx2, by2 = c["box"]
        for px, py in [(bx1, by1), (bx2, by1), (bx2, by2), (bx1, by2)]:
            s = (px - in_cx) * ux + (py - in_cy) * uy
            t = (px - in_cx) * vx + (py - in_cy) * vy
            proj_pts.append((s, t))

    s_vals = [p[0] for p in proj_pts]
    s_min = min(s_vals) - margin
    s_max = max(s_vals) + margin
    span = s_max - s_min
    if span < 40.0:
        xs = [c["box"][0] for c in best_inliers] + [c["box"][2] for c in best_inliers]
        ys = [c["box"][1] for c in best_inliers] + [c["box"][3] for c in best_inliers]
        return [
            [max(0.0, min(xs) - margin), max(0.0, min(ys) - margin)],
            [min(float(w), max(xs) + margin), max(0.0, min(ys) - margin)],
            [min(float(w), max(xs) + margin), min(float(h), max(ys) + margin)],
            [max(0.0, min(xs) - margin), min(float(h), max(ys) + margin)],
        ]

    step_s = span / float(num_slices)
    s_stations = [s_min + k * step_s for k in range(num_slices + 1)]

    t_lefts = []
    t_rights = []
    min_thick = max(60.0, max(w, h) * 0.025)

    for s_st in s_stations:
        window_pts = [p[1] for p in proj_pts if abs(p[0] - s_st) <= max(step_s * 0.75, margin * 1.5)]
        if window_pts:
            tl = min(window_pts) - margin
            tr = max(window_pts) + margin
        else:
            weights = [1.0 / (abs(p[0] - s_st) + 1.0) for p in proj_pts]
            tot_w = sum(weights)
            t_mid = sum(p[1] * wt for p, wt in zip(proj_pts, weights)) / tot_w
            tl = t_mid - margin * 1.5
            tr = t_mid + margin * 1.5
        if (tr - tl) < min_thick:
            mid = (tr + tl) * 0.5
            tl = mid - min_thick * 0.5
            tr = mid + min_thick * 0.5
        t_lefts.append(tl)
        t_rights.append(tr)

    def smooth(vals):
        res = []
        m = len(vals)
        for i in range(m):
            v_prev = vals[max(0, i - 1)]
            v_curr = vals[i]
            v_next = vals[min(m - 1, i + 1)]
            res.append(v_prev * 0.2 + v_curr * 0.6 + v_next * 0.2)
        return res

    sm_tl = smooth(t_lefts)
    sm_tr = smooth(t_rights)

    left_edge = []
    for k in range(len(s_stations)):
        sk = s_stations[k]
        tk = sm_tl[k]
        px = in_cx + sk * ux + tk * vx
        py = in_cy + sk * uy + tk * vy
        left_edge.append([max(0.0, min(float(w), px)), max(0.0, min(float(h), py))])

    right_edge = []
    for k in range(len(s_stations) - 1, -1, -1):
        sk = s_stations[k]
        tk = sm_tr[k]
        px = in_cx + sk * ux + tk * vx
        py = in_cy + sk * uy + tk * vy
        right_edge.append([max(0.0, min(float(w), px)), max(0.0, min(float(h), py))])

    eps = max(1.5, max(w, h) * 0.007)
    simp_l = _rdp_simplify_pts(left_edge, eps)
    simp_r = _rdp_simplify_pts(right_edge, eps)
    poly = simp_l + simp_r
    return [[round(float(p[0]), 1), round(float(p[1]), 1)] for p in poly]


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
    project_meta: Optional[Dict[str, Any]] = None,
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

    # 3. Macro Grounding DINO detection (or full frame fallback if no detector provided)
    if gd is None or gd_proc is None:
        return {
            "box": [0.0, 0.0, float(w), float(h)],
            "polygon": [[0.0, 0.0], [float(w), 0.0], [float(w), float(h)], [0.0, float(h)]],
            "coverage_pct": 100.0,
            "confidence": 0.0,
            "is_manual": False,
            "is_full_frame": True,
            "mask": None,
            "seg_scale": scale,
        }

    raw_dets = []
    try:
        macro_text = get_macro_prompt(profile, project_meta)
        try:
            from pipeline import detect
        except ImportError:
            from scripts.pipeline import detect
        raw_dets = detect(gd, gd_proc, small_img, macro_text, box_threshold, text_threshold)
        print(f"[site_roi] Macro detection ('{macro_text[:40]}...') -> {len(raw_dets)} raw candidate boxes", file=sys.stderr)
    except Exception as exc:
        print(f"[site_roi] Grounding DINO detection exception: {exc}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        raw_dets = []

    scale_inv = 1.0 / scale
    raw_cands = []
    for box, score, label in raw_dets:
        bx1, by1, bx2, by2 = [v * scale_inv for v in box]
        bw, bh = bx2 - bx1, by2 - by1
        area_frac = (bw * bh) / float(w * h)
        # Broad corridor tolerance so long viaduct spans and piers across drone frame aren't discarded
        if 0.0005 <= area_frac <= 0.85 and (bw / w) < 0.98 and (bh / h) < 0.98:
            raw_cands.append({"box": [bx1, by1, bx2, by2], "score": float(score), "label": label})
    print(f"[site_roi] Area-filtered candidates: {len(raw_cands)} of {len(raw_dets)}", file=sys.stderr)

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
                
                # Check relative classification:
                # If distractor is clearly stronger than positive signal, drop it
                if best_own == "DISTRACTOR" and neg_sc > (pos_sc * 1.15):
                    continue
                if pos_sc < neg_sc and neg_sc > 0.08:
                    continue
                if pos_sc < 0.04:
                    continue
                c["best_own"] = best_own
                c["pos_sc"] = float(pos_sc)
                c["neg_sc"] = float(neg_sc)
                verified_cands.append(c)
            print(f"[site_roi] SigLIP verified candidates: {len(verified_cands)} of {len(raw_cands)}", file=sys.stderr)
        except Exception as exc:
            print(f"[site_roi] SigLIP2 verification fallback: {exc}", file=sys.stderr)
            traceback.print_exc(file=sys.stderr)
            verified_cands = raw_cands
    else:
        verified_cands = raw_cands

    # Fallback to raw candidates if SigLIP filtered everything out
    if not verified_cands and raw_cands:
        print(f"[site_roi] Fallback to {len(raw_cands)} raw candidates", file=sys.stderr)
        verified_cands = raw_cands

    # Fallback to unfiltered raw detections if even raw_cands is empty
    if not verified_cands and raw_dets:
        print(f"[site_roi] Fallback to {len(raw_dets)} unfiltered raw DINO detections", file=sys.stderr)
        for box, score, label in raw_dets:
            bx1, by1, bx2, by2 = [v * scale_inv for v in box]
            verified_cands.append({"box": [bx1, by1, bx2, by2], "score": float(score), "label": label})

    # If completely empty, propose a default centered corridor boundary
    if not verified_cands:
        print(f"[site_roi] No construction objects detected. Proposing centered corridor boundary.", file=sys.stderr)
        corridor_poly = [
            [round(0.15 * w, 1), round(0.08 * h, 1)],
            [round(0.85 * w, 1), round(0.08 * h, 1)],
            [round(0.85 * w, 1), round(0.92 * h, 1)],
            [round(0.15 * w, 1), round(0.92 * h, 1)],
        ]
        return {
            "box": [round(0.15 * w, 1), round(0.08 * h, 1), round(0.85 * w, 1), round(0.92 * h, 1)],
            "polygon": corridor_poly,
            "coverage_pct": 58.8,
            "confidence": 0.3,
            "is_manual": False,
            "is_full_frame": False,
            "mask": None,
            "seg_scale": scale,
        }

    # Sort verified construction structures by confidence score
    verified_cands.sort(key=lambda b: -b.get("pos_sc", b.get("score", 0.0)))
    # Keep the top verified construction structures (up to 25)
    top_cands = verified_cands[:25]
    all_x1 = float(min(b["box"][0] for b in top_cands))
    all_y1 = float(min(b["box"][1] for b in top_cands))
    all_x2 = float(max(b["box"][2] for b in top_cands))
    all_y2 = float(max(b["box"][3] for b in top_cands))
    site_box = [round(all_x1, 1), round(all_y1, 1), round(all_x2, 1), round(all_y2, 1)]
    top_score = float(max(b.get("pos_sc", b.get("score", 0.5)) for b in top_cands))

    # 5. Robust Geometric Corridor Ribbon Envelope Construction
    # Metro viaducts are linear/perspective corridors. fit_corridor_ribbon applies RANSAC
    # line fitting to candidate centroids to reject distant city/residential false positives,
    # then slices longitudinally to fit a tight ribbon polygon hugging the structure.
    span_x = all_x2 - all_x1
    span_y = all_y2 - all_y1
    is_corridor_geometry = (profile == "metro" or span_x > span_y * 1.4 or span_y > span_x * 1.4)

    if is_corridor_geometry and len(top_cands) >= 2:
        poly = fit_corridor_ribbon(top_cands, w, h, margin=max(35.0, min(w, h) * 0.015))
    else:
        # Compact or building sites: compute tight convex hull with a tight safety margin
        pts = []
        pad = max(25.0, min(w, h) * 0.02)
        for b in top_cands:
            bx1, by1, bx2, by2 = b["box"]
            pts.extend([
                [max(0.0, bx1 - pad), max(0.0, by1 - pad)],
                [min(float(w), bx2 + pad), max(0.0, by1 - pad)],
                [min(float(w), bx2 + pad), min(float(h), by2 + pad)],
                [max(0.0, bx1 - pad), min(float(h), by2 + pad)],
            ])
        hull = convex_hull_2d(pts)
        eps = max(1.5, max(w, h) * 0.007)
        poly = _rdp_simplify_pts(hull, eps)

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
        "mask": None,
        "seg_scale": float(scale),
        "method": "corridor_ribbon",
        "version": 2,
    }


def mask_image_by_polygon(
    image: Image.Image,
    polygon: List[List[float]],
    blur_outside: bool = True,
    feather_radius: int = 15,
    fill_color: Optional[Tuple[int, int, int]] = None,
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

    if fill_color is not None:
        bg = Image.new(image.mode, (w, h), fill_color)
        return Image.composite(image, bg, mask)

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
        if len(poly) >= 3:
            in_site = (overlap_frac >= min_overlap) and (inside_poly or poly_vertex_inside)
        else:
            in_site = (overlap_frac >= min_overlap) and (center_in_box or inside_mask)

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
    badge_text = f"ACTIVE WORKSPACE ({site_roi.get('coverage_pct', 0)}% frame)"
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
        print(f"[site_roi] Running on device: {dev} for {args.image}", file=sys.stderr)
        if str(dev).startswith("cuda"):
            try:
                import torch
                torch.backends.cuda.matmul.allow_tf32 = True
                torch.backends.cudnn.allow_tf32 = True
            except Exception:
                pass
        os.environ.setdefault("HF_HOME", str(ROOT / "models"))
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor
        gd_id = "IDEA-Research/grounding-dino-tiny"
        print(f"[site_roi] Loading Grounding DINO on {dev}...", file=sys.stderr)
        gd_proc = AutoProcessor.from_pretrained(gd_id)
        gd = AutoModelForZeroShotObjectDetection.from_pretrained(gd_id).to(dev).eval()
        sam, sam_proc = None, None
        try:
            from transformers import Sam2Model, Sam2Processor
            sam_id = "facebook/sam2.1-hiera-tiny"
            sam_proc = Sam2Processor.from_pretrained(sam_id)
            sam = Sam2Model.from_pretrained(sam_id).to(dev).eval()
            print(f"[site_roi] SAM 2.1 loaded on {dev}", file=sys.stderr)
        except Exception as sam_exc:
            print(f"[site_roi] SAM 2.1 unavailable ({sam_exc}), using convex hull envelope", file=sys.stderr)
            sam, sam_proc = None, None
        verifier = None
        try:
            from verify import CropVerifier
            v_id = "google/siglip2-base-patch16-224"
            verifier = CropVerifier(v_id, device=dev, batch_size=32)
            print(f"[site_roi] SigLIP2 verifier loaded on {dev}", file=sys.stderr)
        except Exception as v_exc:
            print(f"[site_roi] SigLIP2 verifier unavailable ({v_exc}), proceeding with raw DINO detections", file=sys.stderr)
            verifier = None
        roi_data = detect_construction_site_roi(
            gd, gd_proc, sam, sam_proc, img, profile=args.profile, verifier=verifier
        )
    except Exception as exc:
        print(f"[site_roi] Execution failure: {exc}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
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
    sys.exit(main())

