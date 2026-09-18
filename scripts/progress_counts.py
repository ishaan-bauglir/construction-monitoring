"""Per-capture element counts, levels, coverage and deltas for the progress UI.

Reads outputs/*_instances.json (any taxonomy - classes read dynamically),
plus config/captures.json (dates/labels), config/class_labels.json (headline
groups) and config/plan.json (optional expected totals for a true % complete).

Writes:
  ui/data.json                 full payload consumed by the static UI
  outputs/progress_counts.csv  one row per capture per group (Excel-friendly)

stdlib only (json, csv, os, statistics) - no numpy/Pillow, so this runs
regardless of the Smart App Control DLL situation.

Levels ("floors"): distinct horizontal bands from detection centroids' y.
Centroids within LEVEL_GAP_FRAC of image height merge into one band.
"""

from __future__ import annotations

import csv
import json
import os
import statistics
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT_DIR = ROOT / "outputs"
UI_DIR = ROOT / "ui"

LEVEL_GAP_FRAC = 0.12  # bands closer than this of image height merge
PALETTE = [
    "#FF3B30", "#FF9500", "#FFD60A", "#34C759", "#64D2FF",
    "#0A84FF", "#BF5AF2", "#FF375F", "#AC8E68", "#6E6E73",
]


def load_json(path: Path, default):
    try:
        with open(path, "r", encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def levels_from_centroids(centroids: list, height: float) -> list:
    """[n_bands, members-per-band] from (x, y) centroids; near bands merge."""
    if not centroids or height <= 0:
        return 0, []
    ys = sorted(c[1] for c in centroids if isinstance(c, (list, tuple)) and len(c) == 2)
    if not ys:
        return 0, []
    gap = LEVEL_GAP_FRAC * height
    bands = [[ys[0]]]
    for y in ys[1:]:
        if y - bands[-1][-1] <= gap:
            bands[-1].append(y)
        else:
            bands.append([y])
    return len(bands), [len(b) for b in bands]


def coverage(area_px: float, width: float, height: float) -> float:
    area_img = max(1.0, float(width) * float(height))
    return min(1.0, max(0.0, float(area_px) / area_img))


def map_group(cls_name: str, labels: dict) -> str:
    hit = (labels.get("mapping") or {}).get(str(cls_name).lower())
    if hit:
        return hit
    if str(cls_name).lower() in (labels.get("groups") or {}):
        return str(cls_name).lower()
    return str(cls_name)


def relative_pct(count: float, best: float) -> float:
    return round(100.0 * min(1.0, count / best), 1) if best > 0 else 0.0


def plan_pct(count: float, expected: float):
    if not expected or expected <= 0:
        return None
    return round(100.0 * min(1.0, count / expected), 1)


def aggregate_capture(rep: dict, labels: dict) -> dict:
    dets = rep.get("detections", []) or []
    w = float(rep.get("width") or 0)
    h = float(rep.get("height") or 0)
    by_class, by_group, areas_class = {}, {}, {}
    centroids = []
    for d in dets:
        cls = str(d.get("class", "?"))
        grp = map_group(cls, labels)
        by_class[cls] = by_class.get(cls, 0) + 1
        by_group[grp] = by_group.get(grp, 0) + 1
        a = float(d.get("area_px") or 0)
        areas_class[cls] = areas_class.get(cls, 0.0) + a
        c = d.get("centroid")
        if isinstance(c, (list, tuple)) and len(c) == 2:
            centroids.append(c)
    n_levels, band_sizes = levels_from_centroids(centroids, h)
    area_by_group = {}
    for cls, a in areas_class.items():
        g = map_group(cls, labels)
        area_by_group[g] = area_by_group.get(g, 0.0) + a
    total_area = sum(areas_class.values())
    mean_score = round(statistics.fmean([float(d.get("score") or 0) for d in dets]), 4) if dets else 0.0
    return {
        "n_detections": len(dets),
        "by_class": dict(sorted(by_class.items(), key=lambda kv: -kv[1])),
        "by_group": dict(sorted(by_group.items(), key=lambda kv: -kv[1])),
        "coverage_total": round(coverage(total_area, w, h), 4),
        "coverage_by_group": {k: round(coverage(v, w, h), 4) for k, v in area_by_group.items()},
        "levels": n_levels,
        "band_sizes": band_sizes,
        "mean_score": mean_score,
    }

def _orig_suffix(image_field: str) -> str:
    low = str(image_field).lower()
    for ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
        if low.endswith(ext):
            return ext
    return ".jpg"


def orig_path(stem: str, suffix: str) -> str:
    """Original photo location for the LEGACY (root) layout only."""
    for d in ("uploads", "sample_images"):
        if (ROOT / d / f"{stem}{suffix}").exists():
            return f"../{d}/{stem}{suffix}"
    return f"../sample_images/{stem}{suffix}"


def main(project: Path | None = None) -> int:
    """Build the dashboard payload. No project arg = legacy root layout."""
    labels = load_json(ROOT / "config" / "class_labels.json", {})
    if project is not None:
        out_dir = project / "outputs"
        captures_meta = load_json(project / "captures.json", {})
        plan = load_json(project / "plan.json", {})
        meta = load_json(project / "project.json", {}) or {}
        proj_name = meta.get("name") or project.name
        data_path = project / "data.json"
        csv_path = project / "progress_counts.csv"
        uploads_dir = project / "uploads"
        url_base = f"/projects/{project.name}"
    else:
        out_dir = OUT_DIR
        captures_meta = load_json(ROOT / "config" / "captures.json", {})
        plan = load_json(ROOT / "config" / "plan.json", {})
        proj_name = "construction-monitoring"
        data_path = UI_DIR / "data.json"
        csv_path = OUT_DIR / "progress_counts.csv"
        uploads_dir = ROOT / "uploads"
        url_base = ".."
    plan = {k: v for k, v in plan.items() if not str(k).startswith("_")}

    files = sorted(out_dir.glob("*_instances.json"))
    if not files:
        # An empty project is a valid state, not an error: the UI renders its
        # waiting-for-data layout from a zero-capture payload (Tidwell's Empty
        # State - the screen must render from data, not from a special case).
        g_list = list((labels.get("groups") or {}).keys())
        gmeta = {}
        for i, g in enumerate(g_list):
            info = (labels.get("groups") or {}).get(g)
            gmeta[g] = {
                "label": info.get("label", g) if isinstance(info, dict) else g,
                "color": (info.get("color") if isinstance(info, dict) and info.get("color")
                          else PALETTE[i % len(PALETTE)]),
            }
        empty = {
            "project": proj_name,
            "project_id": project.name if project is not None else "",
            "mode": "relative",
            "n_captures": 0,
            "groups": g_list,
            "group_meta": gmeta,
            "classes": [],
            "best_observed": {},
            "plan_expected": {},
            "captures": [],
        }
        data_path.parent.mkdir(parents=True, exist_ok=True)
        with open(data_path, "w", encoding="utf-8") as f:
            json.dump(empty, f, indent=1, ensure_ascii=False)
        print(f"no captures yet -> wrote empty payload to {data_path.name}")
        return 0

    rows = []
    for path in files:
        stem = path.name[: -len("_instances.json")]
        with open(path, "r", encoding="utf-8") as f:
            rep = json.load(f)
        agg = aggregate_capture(rep, labels)
        m = (captures_meta or {}).get(stem) or {}
        date = str(m.get("date") or "").strip()
        try:
            mtime = os.path.getmtime(path)
        except OSError:
            mtime = 0.0
        sort_date = date if date else "9999-99-99"
        suf = _orig_suffix(rep.get("image", ""))
        if project is not None:
            original = f"{url_base}/uploads/{stem}{suf}"
            if not (uploads_dir / f"{stem}{suf}").exists():
                original = orig_path(stem, suf)
        else:
            original = orig_path(stem, suf)
        rows.append({
            "stem": stem,
            "image": str(rep.get("image", "")),
            "width": rep.get("width"), "height": rep.get("height"),
            "label": str(m.get("label") or stem),
            "date": date or datetime.fromtimestamp(mtime).strftime("%Y-%m-%d"),
            "zone": str(m.get("zone") or ""),
            "storey": str(m.get("storey") or ""),
            "files": {
                "original": original,
                "annotated": f"{url_base}/outputs/{stem}_annotated.png",
                "boxes": f"{url_base}/outputs/{stem}_boxes.png",
                "masks": f"{url_base}/outputs/{stem}_masks.png",
            },
            "taxonomy": rep.get("taxonomy", {}),
            **agg,
            "_sort": (sort_date, mtime),
        })
    rows.sort(key=lambda r: (r["_sort"][0], r["_sort"][1]))
    for r in rows:
        del r["_sort"]

    cfg_groups = list((labels.get("groups") or {}).keys())
    groups = list(cfg_groups)
    for r in rows:
        for g in r["by_group"]:
            if g not in groups:
                groups.append(g)
    classes = sorted({c for r in rows for c in r["by_class"]})
    best = {g: max((r["by_group"].get(g, 0) for r in rows), default=0) for g in groups}

    def group_label(g: str) -> str:
        info = (labels.get("groups") or {}).get(g)
        return info.get("label", g) if isinstance(info, dict) else g

    def group_color(g: str, i: int) -> str:
        info = (labels.get("groups") or {}).get(g)
        if isinstance(info, dict) and info.get("color"):
            return info["color"]
        return PALETTE[i % len(PALETTE)]

    group_meta = {g: {"label": group_label(g), "color": group_color(g, i)}
                  for i, g in enumerate(groups)}

    prev = None
    for r in rows:
        deltas, pct_rel, pct_plan = {}, {}, {}
        for g in groups:
            n = r["by_group"].get(g, 0)
            pct_rel[g] = relative_pct(n, best.get(g, 0))
            exp = plan.get(group_meta[g]["label"]) or plan.get(g)
            pct_plan[g] = plan_pct(n, float(exp)) if exp else None
            deltas[g] = (n - prev["by_group"].get(g, 0)) if prev else None
        r["delta"] = deltas
        r["pct_relative"] = pct_rel
        r["pct_plan"] = pct_plan
        r["delta_total"] = (r["n_detections"] - prev["n_detections"]) if prev else None
        r["delta_levels"] = (r["levels"] - prev["levels"]) if prev else None
        prev = r

    has_plan = any(v is not None for r in rows for v in r["pct_plan"].values())
    payload = {
        "project": proj_name,
        "project_id": project.name if project is not None else "",
        "mode": "plan" if has_plan else "relative",
        "n_captures": len(rows),
        "groups": groups,
        "group_meta": group_meta,
        "classes": classes,
        "best_observed": best,
        "plan_expected": plan,
        "captures": rows,
    }
    data_path.parent.mkdir(parents=True, exist_ok=True)
    with open(data_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, indent=1, ensure_ascii=False)

    with open(csv_path, "w", encoding="utf-8", newline="") as f:
        wri = csv.writer(f)
        wri.writerow(["capture", "date", "label", "group", "count",
                      "delta_vs_prev", "pct_relative", "pct_plan", "coverage",
                      "levels", "delta_levels", "n_detections", "mean_score"])
        for r in rows:
            for g in groups:
                wri.writerow([
                    r["stem"], r["date"], r["label"], group_meta[g]["label"],
                    r["by_group"].get(g, 0),
                    "" if r["delta"][g] is None else r["delta"][g],
                    r["pct_relative"][g],
                    "" if r["pct_plan"][g] is None else r["pct_plan"][g],
                    r["coverage_by_group"].get(g, 0.0),
                    r["levels"],
                    "" if r["delta_levels"] is None else r["delta_levels"],
                    r["n_detections"], r["mean_score"],
                ])

    for r in rows:
        head = ", ".join(
            f"{group_meta[g]['label']} {r['by_group'].get(g, 0)}"
            + ("" if r["delta"][g] is None else f" ({r['delta'][g]:+d})")
            for g in groups[:3])
        print(f"  {r['date']}  {r['label']:<12} levels={r['levels']}  {head}")
    print(f"\nwrote {data_path.relative_to(ROOT)} ({len(rows)} captures) "
          f"+ {csv_path.relative_to(ROOT)} [mode={payload['mode']}]")
    return 0


if __name__ == "__main__":
    import sys

    _p = Path(sys.argv[1]) if len(sys.argv) > 1 else None
    raise SystemExit(main(_p))
