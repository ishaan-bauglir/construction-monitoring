"""A/B benchmark: detector checkpoints on the same images (detection only).

Runs each model over the image set with the same class profile + thresholds,
prints per-class counts and timings, saves <tag>_<stem>_boxes.png and a JSON
summary into --out. Use it to pick detection.model_id for config/classes.json.

Run:
  .venv\\Scripts\\python.exe tools\\bench.py --models tiny,base,mm-tiny
"""

from __future__ import annotations

import argparse
import copy
import gc
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from PIL import Image, ImageDraw, ImageOps  # noqa: E402

import pipeline as P  # noqa: E402
import render as R  # noqa: E402

IMG_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}

MODEL_TAGS = {
    "tiny": "IDEA-Research/grounding-dino-tiny",
    "base": "IDEA-Research/grounding-dino-base",
    "mm-tiny": "openmmlab-community/mm_grounding_dino_tiny_o365v1_goldg",
    "mm-base": "openmmlab-community/mm_grounding_dino_base_o365v1_goldg_v3det",
}


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="benchmark detector checkpoints")
    ap.add_argument("--images", default=str(ROOT / "sample_images"))
    ap.add_argument("--config", default=str(ROOT / "config" / "classes.json"))
    ap.add_argument("--out", default=str(ROOT / "outputs" / "_bench"))
    ap.add_argument("--models", default="tiny",
                    help="comma list of tags (%s) or HF repo ids" % ", ".join(MODEL_TAGS))
    ap.add_argument("--profile", default=None, help="structure (default from config)")
    ap.add_argument("--groups", default=None, help="restrict groups, e.g. columns,walls,slabs")
    ap.add_argument("--pass-mode", choices=["single", "groups"], default=None)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--max-side", type=int, default=None)
    ap.add_argument("--tile", type=int, default=None, help="tile size (0 = off)")
    ap.add_argument("--sheet", action="store_true",
                    help="save a per-class crop contact sheet per image (manual QA)")
    ap.add_argument("--device", default="cpu")
    return ap.parse_args()


def load_gdino(model_id: str, device: str):
    os.environ.setdefault("HF_HOME", str(ROOT / "models"))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    import torch
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

    torch.set_num_threads(min(os.cpu_count() or 8, 12))
    torch.set_grad_enabled(False)
    print(f"\n[model] {model_id}")
    proc = AutoProcessor.from_pretrained(model_id)
    model = AutoModelForZeroShotObjectDetection.from_pretrained(model_id).to(device).eval()
    return proc, model


SHEET_CROP_H = 84


def save_sheet(img: Image.Image, dets: list, out_path: Path, per_class: int = 12) -> bool:
    """Numbered per-class crop contact sheet: eyeball real vs false detections."""
    if not dets:
        return False
    by_class: dict = {}
    for d in dets:
        by_class.setdefault(d["class"], []).append(d)
    rows = sorted(by_class.items(), key=lambda kv: -len(kv[1]))
    font = R.load_font(13)
    pad, label_h, cell_w = 6, 26, 150
    w, h = img.size
    sheet_w = pad + per_class * cell_w + pad
    sheet_h = pad + len(rows) * (label_h + SHEET_CROP_H + pad)
    sheet = Image.new("RGB", (sheet_w, sheet_h), (24, 24, 28))
    draw = ImageDraw.Draw(sheet)
    y = pad
    for cls, ds in rows:
        draw.text((pad, y + 4), f"{cls}  n={len(by_class[cls])}",
                  fill=(255, 255, 255), font=font)
        y += label_h
        x = pad
        for i, d in enumerate(sorted(ds, key=lambda d: -d["score"])[:per_class], 1):
            x1, y1, x2, y2 = (int(round(v)) for v in d["box_xyxy"])
            crop = img.crop((max(0, x1), max(0, y1), min(w, x2), min(h, y2)))
            if crop.width < 4 or crop.height < 4:
                continue
            s = SHEET_CROP_H / crop.height
            crop = crop.resize((max(1, int(crop.width * s)), SHEET_CROP_H))
            if x + crop.width > sheet_w - pad:
                break
            sheet.paste(crop, (x, y))
            draw.text((x + 2, y + 2), f"#{i} {d['score']:.2f}",
                      fill=(255, 230, 80), font=font)
            x += crop.width + pad
        y += SHEET_CROP_H + pad
    sheet.save(out_path)
    return True


def bench_model(tag: str, model_id: str, files, cfg: dict, args, out_dir: Path) -> dict:
    proc, model = load_gdino(model_id, args.device)
    _profile, classes = P.resolve_profile(cfg, args.profile)
    prompt_map = P.build_prompt_map(classes)
    color_map = {c["name"]: R.hex_to_rgb(c["color"]) for c in classes}

    results = []
    for path in files:
        img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
        w, h = img.size
        t0 = time.perf_counter()
        raw = P.detect_passes(model, proc, img, classes, cfg["detection"], args)
        dt = time.perf_counter() - t0
        dets = P.collect_detections(raw, classes, 1.0, (w, h), cfg["detection"], prompt_map)

        counts: dict = {}
        for d in dets:
            counts[d["class"]] = counts.get(d["class"], 0) + 1

        boxes_img = img.copy()
        draw = ImageDraw.Draw(boxes_img, "RGBA")
        R.draw_boxes(draw, dets, R.load_font(14), color_map, line_width=2)
        R.draw_legend(draw, counts, color_map, R.load_font(14))
        boxes_img.save(out_dir / f"{tag}_{path.stem}_boxes.png")
        if getattr(args, "sheet", False):
            save_sheet(img, dets, out_dir / f"{tag}_{path.stem}_sheet.png")

        results.append({"image": path.name, "seconds": round(dt, 1),
                        "detections": len(dets), "counts": counts})
        print(f"  {path.name}: {len(dets)} dets in {dt:.0f}s  "
              + ", ".join(f"{k}:{v}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1])))

    del model, proc
    gc.collect()
    return {"tag": tag, "model_id": model_id, "images": results}


def main() -> int:
    args = parse_args()
    cfg = P.load_config(args.config)

    src = Path(args.images)
    if src.is_dir():
        files = sorted(p for p in src.iterdir() if p.suffix.lower() in IMG_EXTS)
    else:
        files = [src]
    if args.limit > 0:
        files = files[: args.limit]
    if not files:
        print(f"No images found in {src}")
        return 1

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    tokens = [t.strip() for t in args.models.split(",") if t.strip()]
    report = []
    for token in tokens:
        model_id = MODEL_TAGS.get(token, token)
        report.append(bench_model(token, model_id, files, copy.deepcopy(cfg), args, out_dir))

    with open(out_dir / "bench_summary.json", "w", encoding="utf-8") as f:
        json.dump(report, f, indent=1, ensure_ascii=False)

    print("\n=== BENCH SUMMARY (total dets | mean s/image) ===")
    for r in report:
        n = sum(x["detections"] for x in r["images"])
        t = sum(x["seconds"] for x in r["images"])
        print(f"  {r['tag']:<10} {r['model_id']:<62} dets={n:<4} {t / max(1, len(r['images'])):.1f}s/img")
    print(f"\noutputs -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
