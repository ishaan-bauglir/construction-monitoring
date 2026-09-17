"""Probe candidate text phrases against sample images (evidence-based vocabulary).

For each image, runs Grounding DINO once per small chunk of candidate phrases
(small chunks keep cross-phrase interference low), then aggregates per phrase:
hit count, score distribution and sample boxes. Writes a JSON report and a crop
contact sheet so the vocabulary in config/classes.json can be curated from
evidence instead of guesses.

Run:
  .venv\\Scripts\\python.exe tools\\probe_prompts.py --images sample_images
"""

from __future__ import annotations

import argparse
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
SHEET_CROP_H = 84
MAX_ROWS = 60


def parse_args() -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="probe candidate GDINO phrases per image")
    ap.add_argument("--images", default=str(ROOT / "sample_images"))
    ap.add_argument("--config", default=str(ROOT / "config" / "prompt_candidates.json"))
    ap.add_argument("--out", default=str(ROOT / "outputs" / "_probe"))
    ap.add_argument("--gdino", default="IDEA-Research/grounding-dino-tiny")
    ap.add_argument("--threshold", type=float, default=0.12)
    ap.add_argument("--text-threshold", type=float, default=0.10)
    ap.add_argument("--max-side", type=int, default=1024)
    ap.add_argument("--chunk", type=int, default=12, help="phrases per GDINO pass")
    ap.add_argument("--crops", type=int, default=3, help="sample crops per phrase row")
    ap.add_argument("--limit", type=int, default=0, help="probe only first N images")
    ap.add_argument("--device", default="cpu")
    return ap.parse_args()


def load_models(model_id: str, device: str):
    os.environ.setdefault("HF_HOME", str(ROOT / "models"))
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    import torch
    from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor

    torch.set_num_threads(min(os.cpu_count() or 8, 12))
    torch.set_grad_enabled(False)
    print(f"[models] {model_id}")
    proc = AutoProcessor.from_pretrained(model_id)
    model = AutoModelForZeroShotObjectDetection.from_pretrained(model_id).to(device).eval()
    return proc, model


def phrase_for(label: str, chunk: list):
    """Map a returned text label back to the chunk phrase it came from."""
    lab = P._norm(label)
    best, best_len = None, 0
    for ph, _exp in chunk:
        p = P._norm(ph)
        if p and (p in lab or lab in p) and len(p) > best_len:
            best, best_len = ph, len(p)
    return best


def probe_image(path: Path, proc, model, args, phrases: list):
    img = ImageOps.exif_transpose(Image.open(path)).convert("RGB")
    det_img, _scale = P.resize_keep_ratio(img, args.max_side)
    chunks = [phrases[i : i + args.chunk] for i in range(0, len(phrases), args.chunk)]
    stats = {
        ph: {"expect": exp, "hits": 0, "max_score": 0.0, "scores": [], "boxes": []}
        for ph, exp in phrases
    }
    t0 = time.perf_counter()
    for chunk in chunks:
        text = ". ".join(ph for ph, _ in chunk) + "."
        raw = P.detect(model, proc, det_img, text, args.threshold, args.text_threshold)
        for box, score, label in raw:
            ph = phrase_for(label, chunk)
            if ph is None:
                continue
            st = stats[ph]
            st["hits"] += 1
            st["scores"].append(round(float(score), 4))
            st["max_score"] = max(st["max_score"], float(score))
            st["boxes"].append([round(float(v), 1) for v in box])
    dt = time.perf_counter() - t0
    return det_img, stats, dt, len(chunks)


def save_sheet(det_img, stats: dict, out_path: Path, k: int) -> bool:
    rows = [(ph, st) for ph, st in stats.items() if st["hits"] > 0]
    rows.sort(key=lambda kv: (-kv[1]["max_score"], -kv[1]["hits"]))
    rows = rows[:MAX_ROWS]
    if not rows:
        return False
    font = R.load_font(13)
    w, h = det_img.size
    cell_w = 150
    pad = 6
    label_h = 30
    sheet_w = pad + k * cell_w + pad
    sheet_h = pad + len(rows) * (label_h + SHEET_CROP_H + pad)
    sheet = Image.new("RGB", (sheet_w, sheet_h), (24, 24, 28))
    draw = ImageDraw.Draw(sheet)
    y = pad
    for ph, st in rows:
        draw.text(
            (pad, y + 4),
            f"{ph}  n={st['hits']} max={st['max_score']:.2f} [{st['expect'] or '-'}]",
            fill=(255, 255, 255),
            font=font,
        )
        y += label_h
        boxes = sorted(st["boxes"], key=lambda b: -(b[2] - b[0]) * (b[3] - b[1]))[:k]
        x = pad
        for b in boxes:
            x1, y1, x2, y2 = (int(round(v)) for v in b)
            crop = det_img.crop((max(0, x1), max(0, y1), min(w, x2), min(h, y2)))
            if crop.width < 4 or crop.height < 4:
                continue
            s = SHEET_CROP_H / crop.height
            crop = crop.resize((max(1, int(crop.width * s)), SHEET_CROP_H))
            if x + crop.width > sheet_w - pad:
                break
            sheet.paste(crop, (x, y))
            x += crop.width + pad
        y += SHEET_CROP_H + pad
    sheet.save(out_path)
    return True


def main() -> int:
    args = parse_args()
    with open(args.config, "r", encoding="utf-8") as f:
        cands = json.load(f)
    phrases = [(p["phrase"], p.get("expect")) for p in cands["phrases"]]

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
    proc, model = load_models(args.gdino, args.device)

    summary = []
    for path in files:
        print(f"\n=== {path.name} | {len(phrases)} phrases, chunks of {args.chunk} ===")
        det_img, stats, dt, n_chunks = probe_image(path, proc, model, args, phrases)
        print(f"  {n_chunks} GDINO passes in {dt:.0f}s")
        rep = {
            "image": path.name,
            "threshold": args.threshold,
            "text_threshold": args.text_threshold,
            "max_side": args.max_side,
            "phrases": stats,
        }
        with open(out_dir / f"{path.stem}_probe.json", "w", encoding="utf-8") as f:
            json.dump(rep, f, indent=1, ensure_ascii=False)
        has_sheet = save_sheet(det_img, stats, out_dir / f"{path.stem}_sheet.png", args.crops)

        hits = [(ph, st) for ph, st in stats.items() if st["hits"]]
        hits.sort(key=lambda kv: -kv[1]["hits"])
        print(f"  {len(hits)}/{len(phrases)} phrases fired | sheet: {'yes' if has_sheet else 'no'}")
        for ph, st in hits:
            print(f"    {st['hits']:>3}x  max={st['max_score']:.2f}  [{st['expect'] or '-'}]  {ph}")
        summary.append(
            {"image": path.name, "fired": len(hits), "passes": n_chunks, "seconds": round(dt, 1)}
        )

    with open(out_dir / "probe_summary.json", "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
    print(f"\nprobe outputs -> {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

