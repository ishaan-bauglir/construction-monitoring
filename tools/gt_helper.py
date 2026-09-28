"""Generate GT-count helper sheets for the eval photos.

Model-free. Reads an existing run's instance JSON (or the project outputs),
draws numbered boxes on the photo, and writes a crop contact sheet per class.
The point is to make hand-counting fast and unambiguous: you look at the
numbered boxes, then write the true count (and wrong-box count) into
eval/ground_truth.json.

Usage:
  .venv\\Scripts\\python.exe tools/gt_helper.py \
      --run-dir eval/runs/baseline --gt eval/ground_truth.json --out eval/gt_helper
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
COLORS = {"column": (255, 59, 48), "wall": (255, 149, 0), "slab": (10, 132, 255)}
FALLBACK = (230, 230, 230)
CROP_H = 96
MAX_CROPS = 40


def font(size: int = 14):
    try:
        from PIL import ImageFont
        for name in ("segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"):
            try:
                return ImageFont.truetype(name, size)
            except Exception:
                continue
        return ImageFont.load_default()
    except Exception:
        return None


def load_instances(path: Path):
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def _xyxy(det):
    x, y, w, h = det["box_xywh"]
    return (x, y, x + w, y + h)


def numbered_overlay(img: Image.Image, dets: list, fnt) -> Image.Image:
    """Boxes numbered in reading order; confirmed solid, unconfirmed dashed."""
    out = img.copy()
    d = ImageDraw.Draw(out)
    ordered = sorted(dets, key=lambda x: (_xyxy(x)[1], _xyxy(x)[0]))
    for i, det in enumerate(ordered, 1):
        x1, y1, x2, y2 = [int(round(v)) for v in _xyxy(det)]
        color = COLORS.get(det["class"], FALLBACK)
        unconf = bool(det.get("flags"))
        d.rectangle([x1, y1, x2, y2], outline=color, width=3 if not unconf else 1)
        tag = "%d %s%s" % (i, det["class"][:4], "*" if unconf else "")
        tw, th = (fnt.getbbox(tag)[2] if fnt else 8 * len(tag)), 16
        ty = max(0, y1 - th)
        d.rectangle([x1, ty, x1 + tw + 6, ty + th], fill=color)
        d.text((x1 + 3, ty + 1), tag, fill=(0, 0, 0) if color[0] > 180 else (255, 255, 255),
               font=fnt)
    return out


def crop_sheet(img: Image.Image, dets: list, cls: str, fnt) -> Image.Image | None:
    rows = [d for d in sorted(dets, key=lambda x: (_xyxy(x)[1], _xyxy(x)[0]))
            if d["class"] == cls][:MAX_CROPS]
    if not rows:
        return None
    pad = 6
    label_h = 20
    cell_w = 150
    cols = 6
    n_rows = (len(rows) + cols - 1) // cols
    sheet = Image.new("RGB", (pad + cols * (cell_w + pad),
                             pad + n_rows * (CROP_H + label_h + pad)), (24, 24, 28))
    d = ImageDraw.Draw(sheet)
    for i, det in enumerate(rows, 1):
        r, c = divmod(i - 1, cols)
        x0 = pad + c * (cell_w + pad)
        y0 = pad + r * (CROP_H + label_h + pad)
        x1, y1, x2, y2 = [int(round(v)) for v in _xyxy(det)]
        crop = img.crop((max(0, x1), max(0, y1),
                         min(img.width, x2), min(img.height, y2)))
        if crop.width < 2 or crop.height < 2:
            continue
        s = CROP_H / crop.height
        crop = crop.resize((max(1, int(crop.width * s)), CROP_H))
        if crop.width > cell_w:
            crop = crop.crop((0, 0, cell_w, CROP_H))
        flags = ",".join(det.get("flags") or []) or "-"
        d.text((x0, y0), "%d  %.2f  %s" % (i, det["score"], flags[:16]),
               fill=(230, 230, 230), font=fnt)
        sheet.paste(crop, (x0, y0 + label_h))
    return sheet


def main() -> int:
    ap = argparse.ArgumentParser(description="GT count helper sheets")
    ap.add_argument("--gt", default=str(ROOT / "eval" / "ground_truth.json"))
    ap.add_argument("--run-dir", default=str(ROOT / "eval" / "runs" / "baseline"))
    ap.add_argument("--out", default=str(ROOT / "eval" / "gt_helper"))
    args = ap.parse_args()

    with open(args.gt, "r", encoding="utf-8") as f:
        gt = json.load(f)
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    fnt = font(14)
    report = []
    for ph in gt.get("photos", []):
        stem = ph["stem"]
        inst_path = Path(args.run_dir) / ("%s_instances.json" % stem)
        src = ROOT / ph["file"]
        if not inst_path.exists() or not src.exists():
            print("[skip] %s (instances=%s src=%s)" % (stem, inst_path.exists(), src.exists()))
            continue
        inst = load_instances(inst_path)
        dets = inst.get("detections", [])
        img = Image.open(src).convert("RGB")
        overlay = numbered_overlay(img, dets, fnt)
        ov_path = out_dir / ("%s_numbered.png" % stem)
        overlay.save(ov_path)
        made = [ov_path.name]
        for cls in sorted({d["class"] for d in dets}):
            sheet = crop_sheet(img, dets, cls, fnt)
            if sheet is not None:
                sp = out_dir / ("%s_%s_sheet.png" % (stem, cls))
                sheet.save(sp)
                made.append(sp.name)
        counts = {}
        for d in dets:
            counts[d["class"]] = counts.get(d["class"], 0) + 1
        conf = inst.get("counts_confirmed") or {}
        unconf = inst.get("counts_unconfirmed") or {}
        print("%s: %d dets %s | confirmed %s unconfirmed %s -> %s"
              % (stem, len(dets), counts, conf, unconf, ", ".join(made)))
        report.append({"stem": stem, "total": len(dets), "counts": counts,
                       "confirmed": conf, "unconfirmed": unconf, "files": made})

    with open(out_dir / "index.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1)
    print("sheets -> %s" % out_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
