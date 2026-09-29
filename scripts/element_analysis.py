"""Per-element crop inspection: low-resolution pixel analysis + optional vision models.

This is the engine behind the UI's "Element Inspector": you click one detection
box, the server crops it out of the source photo, and this module reports what
that crop actually looks like.

Modes (comma-separated via --mode):
  stats     pure Pillow/numpy pixel analysis of a down-scaled (96 px) copy.
            Always available - no torch, no models, ~10 ms.
  labels    SigLIP2 zero-shot ranking of the crop against a candidate label set
            ("what is this most likely to be?").
  verify    SigLIP2 check of the detector's own class against distractor
            captions, so a confidently-wrong label shows up as a mismatch.
  redetect  re-runs the project's own Grounding DINO pipeline on the crop
            (a low-resolution image, so it is fast) and reports what it finds
            inside the element.

Everything is optional: a mode whose model cannot load records an error string
instead of failing the whole call, so `stats` always works on this machine.

Usage (pick the interpreter for YOUR platform; Windows accepts '/' too):
    Windows: .venv/Scripts/python.exe scripts/element_analysis.py \
    Linux:   .venv/bin/python       scripts/element_analysis.py \
        --image uploads/site1.jpg --box 10,20,120,300 --out outputs/elements/x__0.png \
        --mode all --class column

Prints exactly one JSON object on stdout (progress/log lines go to stderr).
"""

from __future__ import annotations

import argparse
import io
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

DEFAULT_SIGLIP = "google/siglip2-base-patch16-224"

# Generic construction vocabulary used when the caller does not pass --labels.
# Object-identity focused: "what IS this thing?", not abstract site scenery.
GENERIC_LABELS = [
    "a yellow plastic barrel",
    "a blue plastic barrel",
    "a steel drum",
    "a stack of cement bags",
    "a wooden pallet",
    "a stack of plywood sheets",
    "a wheelbarrow",
    "a skip bin full of rubble",
    "a pile of construction rubble and debris",
    "a pile of sand or aggregate",
    "a stack of steel reinforcement bars",
    "a bundle of steel rebar",
    "a steel ladder",
    "a scaffolding frame",
    "a piece of timber formwork",
    "a reinforced concrete column",
    "a load bearing concrete wall",
    "a concrete floor slab",
    "a steel beam",
    "an excavator",
    "a construction worker",
    "a worker wearing a hard hat",
    "a fire extinguisher",
    "a stack of concrete masonry blocks",
    "an electrical conduit or pipe",
    "a roll of wire mesh",
    "a concrete pump hose",
    "a portable site toilet",
    "a site office cabin",
    "a stack of bricks",
]

MATERIAL_RULES = (
    # (label, human explanation) - first match wins, thresholds are documented
    # so a wrong guess is traceable rather than mysterious.
    ("sky / backdrop", "very bright, flat and slightly blue"),
    ("steel / rebar", "dark, high-contrast and low-saturation (thin metal edges)"),
    ("timber / formwork", "warm orange hue with visible grain contrast"),
    ("soil / ground", "brown hue, low contrast, mid brightness"),
    ("vegetation", "green-dominant hue band"),
    ("concrete / cement", "light grey, low saturation, smooth texture"),
)

# --------------------------------------------------------------------------- #
# 1. crop + low-resolution pixel statistics  (no ML, always works)
# --------------------------------------------------------------------------- #

def crop_element(image, box_xywh, pad_frac: float = 0.08):
    """Crop `box_xywh` out of `image` with a little context padding."""
    x, y, w, h = [float(v) for v in box_xywh]
    px, py = w * pad_frac, h * pad_frac
    x1 = max(0, int(round(x - px)))
    y1 = max(0, int(round(y - py)))
    x2 = min(image.width, int(round(x + w + px)))
    y2 = min(image.height, int(round(y + h + py)))
    if x2 - x1 < 4 or y2 - y1 < 4:
        return None
    return image.crop((x1, y1, x2, y2))


def cutout_element(image, mask_path, box_xywh, pad_frac: float = 0.08, bg=(128, 128, 128)):
    """Isolate one element on a neutral background using its SAM mask PNG.

    The mask (full-frame, same size as the source) is re-framed to the mask's
    own bounding box (+ `pad_frac` padding), the source pixels inside the mask
    are kept and everything else becomes `bg` grey. That isolated-object view
    is what reverse-image search (Google Lens "exact matches" / Products tab)
    matches best - a busy construction scene otherwise dominates the query.

    Returns a PIL image or None when the mask cannot be used.
    """
    from PIL import Image, ImageOps

    try:
        x, y, w, h = [float(v) for v in box_xywh]
        mask = Image.open(mask_path)
        mask = ImageOps.exif_transpose(mask).convert("L")
        if mask.size != image.size:
            mask = mask.resize(image.size)
    except Exception:  # noqa: BLE001 - corrupt mask file etc.
        return None
    try:
        import numpy as np

        arr = np.asarray(mask)
        ys, xs = np.nonzero(arr > 127)
        if len(xs) == 0:
            return None
        # Mask bbox wins over the detector box (it is the tighter frame);
        # union them so a clipped mask never loses context.
        x1 = min(int(xs.min()), int(round(x)))
        y1 = min(int(ys.min()), int(round(y)))
        x2 = max(int(xs.max()) + 1, int(round(x + w)))
        y2 = max(int(ys.max()) + 1, int(round(y + h)))
    except Exception:  # noqa: BLE001 - numpy missing etc.
        x1, y1, x2, y2 = int(round(x)), int(round(y)), int(round(x + w)), int(round(y + h))
    fw, fh = max(1, x2 - x1), max(1, y2 - y1)
    px, py = fw * pad_frac, fh * pad_frac
    x1 = max(0, int(round(x1 - px)))
    y1 = max(0, int(round(y1 - py)))
    x2 = min(image.width, int(round(x2 + px)))
    y2 = min(image.height, int(round(y2 + py)))
    if x2 - x1 < 4 or y2 - y1 < 4:
        return None
    fg = image.crop((x1, y1, x2, y2)).convert("RGB")
    m = mask.crop((x1, y1, x2, y2)).convert("L")
    backdrop = Image.new("RGB", fg.size, tuple(int(v) for v in bg))
    return Image.composite(fg, backdrop, m)


def _rgb_to_hue(r: float, g: float, b: float) -> float:
    """Hue in degrees (0-360) from 0-255 RGB. Cheap, no colorsys dependency."""
    mx, mn = max(r, g, b), min(r, g, b)
    d = mx - mn
    if d == 0:
        return 0.0
    if mx == r:
        hue = (60.0 * ((g - b) / d)) % 360.0
    elif mx == g:
        hue = 60.0 * ((b - r) / d) + 120.0
    else:
        hue = 60.0 * ((r - g) / d) + 240.0
    return hue


def pixel_stats(image, low_res: int = 96) -> dict:
    """Describe the crop using a deliberately tiny (96 px) copy.

    "Low resolution" is the point: it is what makes this instant on CPU and it
    is more than enough for brightness / colour / texture summaries.
    """
    import numpy as np
    from PIL import ImageFilter

    small = image.convert("RGB")
    small.thumbnail((low_res, low_res))
    arr = np.asarray(small, dtype=np.float32)  # (h, w, 3)
    r, g, b = arr[..., 0], arr[..., 1], arr[..., 2]

    luma = 0.299 * r + 0.587 * g + 0.114 * b
    brightness = float(luma.mean() / 255.0)
    contrast = float(luma.std() / 255.0)
    sat = float((arr.max(axis=-1) - arr.min(axis=-1)).mean() / 255.0)

    # Edge density: mean gradient magnitude of a find-edges pass, normalised.
    edges = small.convert("L").filter(ImageFilter.FIND_EDGES)
    edge_density = float(np.asarray(edges, dtype=np.float32).mean() / 255.0)

    mean_rgb = [int(round(v)) for v in (r.mean(), g.mean(), b.mean())]
    hue = _rgb_to_hue(*mean_rgb)

    # Dominant colour: coarse 4x4x4 quantisation, most common non-empty bin.
    q = (arr // 64).astype(np.int32)
    flat = q[..., 0] * 16 + q[..., 1] * 4 + q[..., 2]
    counts = np.bincount(flat.ravel(), minlength=64)
    idx = int(counts.argmax())
    dom = [(idx // 16) * 64 + 32, ((idx // 4) % 4) * 64 + 32, (idx % 4) * 64 + 32]
    dominant = {"rgb": dom, "hex": "#%02x%02x%02x" % tuple(min(255, c) for c in dom),
                "share": round(float(counts[idx]) / max(1, flat.size), 3),
                "hue_deg": round(_rgb_to_hue(*dom), 1)}

    return {
        "analyzed_px": [small.width, small.height],
        "crop_px": [image.width, image.height],
        "aspect": round(image.width / max(1, image.height), 3),
        "brightness": round(brightness, 4),
        "contrast": round(contrast, 4),
        "saturation": round(sat, 4),
        "edge_density": round(edge_density, 4),
        "hue_deg": round(hue, 1),
        "mean_rgb": mean_rgb,
        "dominant_color": dominant,
        "texture": "smooth" if edge_density < 0.06 else ("grainy" if edge_density < 0.16 else "busy"),
    }


def material_guess(stats: dict) -> dict:
    """Heuristic material read-out. Deliberately simple and explainable."""
    b = stats["brightness"]
    c = stats["contrast"]
    e = stats["edge_density"]
    s = stats["saturation"]
    hue = stats["hue_deg"]
    r, g, bl = stats["mean_rgb"]

    if b > 0.72 and e < 0.06 and bl >= r:
        return {"label": "sky / backdrop", "confidence": 0.6, "why": MATERIAL_RULES[0][1]}
    if b < 0.45 and e > 0.10 and s < 0.35:
        return {"label": "steel / rebar", "confidence": 0.55, "why": MATERIAL_RULES[1][1]}
    if 15.0 <= hue <= 45.0 and s > 0.25 and c > 0.10:
        return {"label": "timber / formwork", "confidence": 0.45, "why": MATERIAL_RULES[2][1]}
    if 15.0 <= hue <= 55.0 and s >= 0.12 and b < 0.55:
        return {"label": "soil / ground", "confidence": 0.4, "why": MATERIAL_RULES[3][1]}
    if 70.0 <= hue <= 170.0 and g > r and g > bl:
        return {"label": "vegetation", "confidence": 0.45, "why": MATERIAL_RULES[4][1]}
    if s < 0.25 and 0.3 <= b <= 0.85:
        return {"label": "concrete / cement", "confidence": 0.4, "why": MATERIAL_RULES[5][1]}
    return {"label": "mixed / unclear", "confidence": 0.2,
            "why": "colour and texture do not match a simple material profile"}
    # so a wrong guess is traceable rather than mysterious.
    ("sky / backdrop", "very bright, flat and slightly blue"),
    ("steel / rebar", "dark, high-contrast and low-saturation (thin metal edges)"),
    ("timber / formwork", "warm orange hue with visible grain contrast"),
# --------------------------------------------------------------------------- #
# 2. vision-model modes (SigLIP2 zero-shot). Optional: failures are reported,
#    never fatal, so the UI always has something to show.
# --------------------------------------------------------------------------- #

def _load_verifier(model_id: str, device: str = "cpu"):
    """Build the project's own SigLIP2 crop verifier (scripts/verify.py)."""
    import verify as V

    return V.CropVerifier(model_id, device=device)


def _class_captions(cls: str) -> tuple[list[str], list[str]]:
    """(this-class captions, distractor captions) for a verdict on `cls`."""
    import verify as V

    caps: list[str] = []
    try:
        classes = json.loads((ROOT / "config" / "classes.json").read_text(encoding="utf-8"))
        if isinstance(classes, dict):
            classes = classes.get("classes") or []
        wanted = str(cls or "").strip().lower()
        for c in classes:
            names = {str(c.get("name", "")).lower()} | {str(a).lower() for a in (c.get("aliases") or [])}
            if wanted and wanted in names:
                caps = list(c.get("verify") or [f"a photo of a {c.get('name')}"])
                break
    except Exception as exc:  # noqa: BLE001 - captions are best-effort
        _log(f"[captions] classes.json unreadable: {exc}")
    if not caps:
        caps = [f"a photo of a {cls}", f"a close-up of {cls}"] if cls else []
    return caps, list(V.DEFAULT_DISTRACTORS)


def zero_shot_labels(image, labels: list[str], model_id: str, device: str = "cpu") -> dict:
    """Rank the crop against `labels` with SigLIP2 (sigmoid then normalised)."""
    import numpy as np

    verifier = _load_verifier(model_id, device)
    probs = verifier.score_crops([image], labels)[0]
    order = np.argsort(-probs)[: min(8, len(labels))]
    ranked = [{"label": labels[int(i)], "score": round(float(probs[int(i)]), 4)} for i in order]
    top = ranked[0]["score"] if ranked else 0.0
    second = ranked[1]["score"] if len(ranked) > 1 else 0.0
    return {
        "model": model_id,
        "labels": ranked,
        "top": ranked[0]["label"] if ranked else None,
        "top_score": top,
        "margin": round(top - second, 4),
        "confident": top >= 0.25 and (top - second) >= 0.05,
    }


# --------------------------------------------------------------------------- #
# 2b. Tier-2 attribute battery: engineering vocabulary, scored with SigLIP2.
#     Each group is a closed set of contrastive captions ("which of these is
#     this crop most like?"), so the answer is always one of the known values
#     and the CSV/JSON stays columnar across hundreds of elements. This is the
#     fixed schema a later local-VLM ("deep describe") must fill in too.
# --------------------------------------------------------------------------- #

ATTRIBUTE_BATTERY: dict[str, dict[str, list[str]]] = {
    "stage": {
        "question": "Where is this element in the construction sequence?",
        "values": {
            "formwork on (uncured)": [
                "freshly poured concrete with formwork still attached",
                "concrete inside timber or steel shuttering",
            ],
            "freshly stripped (green concrete)": [
                "newly exposed concrete surface just after formwork removal",
                "fresh grey concrete with shutter marks",
            ],
            "cured / finished": [
                "a cured finished concrete surface",
                "an aged concrete element with weathered surface",
            ],
            "bare structure / excavated": [
                "an excavated foundation with exposed earth",
                "bare structural steelwork before concreting",
            ],
        },
    },
    "condition": {
        "question": "What visible condition signals does the surface show?",
        "values": {
            "intact": [
                "an intact undamaged concrete surface",
                "a clean sound structural element",
            ],
            "cracked": [
                "concrete with visible cracks",
                "a fractured structural surface",
            ],
            "rust / staining": [
                "concrete with rust stains or water streaks",
                "corroded steel with rust discolouration",
            ],
            "exposed rebar": [
                "concrete with exposed steel reinforcement bars",
                "broken concrete revealing rebar",
            ],
            "honeycombing / voids": [
                "concrete with honeycombing and air voids",
                "a rough pitted damaged concrete surface",
            ],
        },
    },
    "workface": {
        "question": "What is the state of the workface around this element?",
        "values": {
            "rebar protruding (next level)": [
                "steel reinforcement bars protruding upward from concrete",
                "vertical starter bars sticking out of a concrete element",
            ],
            "scaffold / access present": [
                "scaffolding tubes erected around a structure",
                "a working platform built against the element",
            ],
            "clean / no activity": [
                "a finished element with no construction activity around it",
                "a clean structural element on site",
            ],
        },
    },
    "surface": {
        "question": "What is the surface finish of this element?",
        "values": {
            "smooth / formed": [
                "a smooth formed concrete surface",
                "a flat even finished surface",
            ],
            "rough / textured": [
                "a rough coarse concrete texture",
                "an uneven gritty surface",
            ],
            "clad / covered": [
                "a surface covered by panels or sheeting",
                "an element wrapped in protective covering",
            ],
        },
    },
}


def attribute_battery(image, model_id: str, device: str = "cpu") -> dict:
    """Score every battery group and pick the best value in each.

    Within a group the caption scores are averaged per value (mean pooling —
    a wrong crop must lose against *all* of a value's paraphrases, not just
    one), then softmax-normalised so the numbers behave like shares of vote.
    """
    import numpy as np

    verifier = _load_verifier(model_id, device)
    groups: dict[str, dict] = {}
    for gname, spec in ATTRIBUTE_BATTERY.items():
        labels: list[str] = []
        spans: list[tuple[int, int]] = []
        for val, caps in spec["values"].items():
            spans.append((len(labels), len(labels) + len(caps)))
            labels.extend(caps)
        probs = verifier.score_crops([image], labels)[0]
        values: list[dict] = []
        for (val, caps), (a, b) in zip(spec["values"].items(), spans):
            values.append({"value": val, "score": round(float(np.mean(probs[a:b])), 4)})
        total = sum(v["score"] for v in values) or 1.0
        for v in values:
            v["share"] = round(v["score"] / total, 4)
        values.sort(key=lambda v: -v["score"])
        groups[gname] = {
            "question": spec["question"],
            "top": values[0]["value"],
            "top_share": values[0]["share"],
            "values": values,
        }
    return {
        "model": model_id,
        "groups": groups,
        "topline": {g: d["top"] for g, d in groups.items()},
    }


def verify_class(image, cls: str, model_id: str, device: str = "cpu") -> dict:
    """Is this crop really `cls`? Compare its own captions against distractors."""
    import numpy as np

    own, noise = _class_captions(cls)
    if not own:
        return {"verdict": "unknown", "reason": "no class given"}
    labels = own + noise
    verifier = _load_verifier(model_id, device)
    scores = verifier.score_crops([image], labels)[0]
    n_own = len(own)
    own_best = float(scores[:n_own].max())
    best = int(np.argmax(scores))
    own_top = best < n_own
    verdict = "match" if (own_top and own_best >= 0.30) else ("weak" if own_best >= 0.14 else "mismatch")
    return {
        "model": model_id,
        "expected": cls,
        "own_captions": own,
        "own_score": round(own_best, 4),
        "top_label": labels[best],
        "top_is_expected": own_top,
        "top_score": round(float(scores[best]), 4),
        "verdict": verdict,
    }


# --------------------------------------------------------------------------- #
# 3. re-detect: run the project's own Grounding DINO pipeline on the crop.
#    The crop is a low-resolution image, so the pass is quick, and reusing
#    pipeline.py keeps one detector implementation to maintain.
# --------------------------------------------------------------------------- #

def redetect(crop_path, phrase: str = "", box_thr: float = 0.20, timeout_s: int = 600) -> dict:
    """Detect objects inside the crop with the project pipeline (subprocess)."""
    import shutil
    import tempfile

    out_dir = Path(tempfile.mkdtemp(prefix="cm_redetect_"))
    phrase = (phrase or "").strip() or "an object"
    cmd = [
        sys.executable, str(ROOT / "scripts" / "pipeline.py"),
        "--query", phrase,
        "--fast",
        "--images", str(crop_path),
        "--out", str(out_dir),
        "--box-threshold", str(box_thr),
    ]
    try:
        proc = subprocess.run(
            cmd, cwd=str(ROOT), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=int(timeout_s),
        )
    except subprocess.TimeoutExpired:
        return {"available": True, "phrase": phrase,
                "error": f"redetect timed out after {timeout_s}s"}
    finally:
        shutil.rmtree(out_dir, ignore_errors=True)
    if proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-3:]
        return {"available": True, "phrase": phrase,
                "error": f"pipeline exit {proc.returncode}: {' | '.join(tail)[:300]}"}
    report = next(out_dir.glob("*_instances.json"), None)
    if report is None:
        return {"available": True, "phrase": phrase, "error": "pipeline wrote no instances file"}
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"available": True, "phrase": phrase, "error": f"instances unreadable: {exc}"}
    dets = data.get("detections") or []
    by_class: dict = {}
    for d in dets:
        key = str(d.get("class") or "?")
        by_class[key] = by_class.get(key, 0) + 1
    return {
        "available": True,
        "model": data.get("model_detection"),
        "phrase": phrase,
        "box_threshold": box_thr,
        "detections_found": len(dets),
        "by_class": by_class,
        "top_score": max((float(d.get("score") or 0.0) for d in dets), default=0.0),
        "boxes": [
            {"class": d.get("class"), "score": d.get("score"), "box_xywh": d.get("box_xywh"),
             "prompt": d.get("prompt")}
            for d in dets[:8]
        ],
    }


# --------------------------------------------------------------------------- #
# 4. CLI
# --------------------------------------------------------------------------- #

def element_summary(result: dict, cls: str = "") -> str:
    """One-line, deterministic read of an element from its own results.

    No language model is involved: the sentence is assembled from the numbers
    already computed, so the same crop always produces the same wording and
    every claim in it is traceable to a field of this JSON.
    """
    modes = result.get("modes") or {}
    lb = modes.get("labels") or {}
    vf = modes.get("verify") or {}
    ba = modes.get("battery") or {}
    bits: list[str] = []

    top = (ba.get("topline") or {})
    eng = " · ".join(f"{g}: {top[g]}" for g in ("stage", "condition", "workface", "surface") if top.get(g))
    if eng:
        bits.append(f"engineering read — {eng}")

    if lb.get("top"):
        pct = int(round(float(lb.get("top_score") or 0) * 100))
        bits.append(f"likely identity: {lb['top']} ({pct}%)")
    if vf.get("verdict"):
        who = cls or vf.get("expected") or "class"
        line = f"{who} check: {vf['verdict']}"
        if vf.get("top_label"):
            line += (f" (own {float(vf.get('own_score') or 0):.2f} vs "
                     f"{vf['top_label']} {float(vf.get('top_score') or 0):.2f})")
        bits.append(line)
    if not bits:
        errs = result.get("errors") or {}
        if errs:
            bits.append("analysis incomplete: " + "; ".join(str(v)[:80] for v in errs.values()))
        else:
            bits.append("no analysis results")
    return " · ".join(bits)


def parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="Analyse one detected element crop.")
    p.add_argument("--image", required=True, help="source photo path")
    p.add_argument("--box", required=True, help="x,y,w,h in source pixels")
    p.add_argument("--out", required=True, help="where to write the crop PNG")
    p.add_argument("--pad", type=float, default=0.08, help="context padding fraction")
    p.add_argument("--max-side", type=int, default=768, help="cap on the stored crop's longest side")
    p.add_argument("--low-res", type=int, default=96, help="side of the down-scaled copy used for stats")
    p.add_argument("--mode", default="all",
                   help="comma list of stats,labels,verify,redetect; "
                        "'ai' or 'all' = stats+labels+verify in one pass")
    p.add_argument("--class", dest="cls", default="", help="expected class (for verify)")
    p.add_argument("--phrase", default="", help="text prompt for redetect")
    p.add_argument("--labels", default="", help="comma-separated labels for the zero-shot ranking")
    p.add_argument("--siglip-model", default=DEFAULT_SIGLIP)
    p.add_argument("--device", default="cpu")
    p.add_argument("--redetect-threshold", type=float, default=0.20)
    p.add_argument("--json-out", default="", help="also write the result JSON here")
    return p.parse_args(argv)


def main(argv=None) -> int:
    t0 = time.time()
    args = parse_args(argv)

    modes = {m.strip() for m in str(args.mode).split(",") if m.strip()}
    if "all" in modes:
        modes = {"labels", "verify", "battery"}
    if "ai" in modes:
        # One button, one model load: identity + verify + Tier-2 battery.
        modes = {"labels", "verify", "battery"}
    if "everything" in modes:
        modes = {"labels", "verify", "battery", "redetect"}

    result: dict = {"ok": False, "modes": {}, "errors": {}}
    try:
        from PIL import Image, ImageOps

        image = Image.open(args.image)
        image = ImageOps.exif_transpose(image).convert("RGB")
    except Exception as exc:  # noqa: BLE001
        result["errors"]["load"] = f"{type(exc).__name__}: {exc}"
        print(json.dumps(result))
        return 1
    result["image_size"] = [image.width, image.height]

    try:
        box = [float(v) for v in str(args.box).replace(";", ",").split(",")]
        if len(box) != 4:
            raise ValueError("need 4 numbers")
    except ValueError as exc:
        result["errors"]["box"] = f"bad --box: {exc}"
        print(json.dumps(result))
        return 1
    result["box_xywh"] = box

    crop = crop_element(image, box, pad_frac=args.pad)
    if crop is None:
        result["errors"]["crop"] = "box is empty or outside the image"
        print(json.dumps(result))
        return 1

    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    if max(crop.size) > args.max_side:
        crop = crop.copy()
        crop.thumbnail((args.max_side, args.max_side))
    crop.convert("RGB").save(out_path, format="PNG")
    result["crop"] = str(out_path)
    result["crop_size"] = [crop.width, crop.height]
    result["pad"] = args.pad

    if "stats" in modes:
        try:
            st = pixel_stats(crop, low_res=args.low_res)
            st["material_guess"] = material_guess(st)
            result["modes"]["stats"] = st
        except Exception as exc:  # noqa: BLE001
            result["errors"]["stats"] = f"{type(exc).__name__}: {exc}"

    labels = [x.strip() for x in str(args.labels).split(",") if x.strip()]
    if not labels:
        # Object identity first: the detector's own class captions, then the
        # generic site-object vocabulary (so "yellow barrel" can win as a name,
        # not just "site equipment").
        labels = list(GENERIC_LABELS)
        if args.cls:
            own, _ = _class_captions(args.cls)
            labels = own + labels
    if "labels" in modes:
        try:
            result["modes"]["labels"] = zero_shot_labels(crop, labels, args.siglip_model, args.device)
        except Exception as exc:  # noqa: BLE001
            result["errors"]["labels"] = f"{type(exc).__name__}: {exc}"

    if "verify" in modes:
        if not args.cls:
            result["errors"]["verify"] = "no --class given"
        else:
            try:
                result["modes"]["verify"] = verify_class(crop, args.cls, args.siglip_model, args.device)
            except Exception as exc:  # noqa: BLE001
                result["errors"]["verify"] = f"{type(exc).__name__}: {exc}"

    if "battery" in modes:
        try:
            result["modes"]["battery"] = attribute_battery(crop, args.siglip_model, args.device)
        except Exception as exc:  # noqa: BLE001
            result["errors"]["battery"] = f"{type(exc).__name__}: {exc}"

    if "redetect" in modes:
        try:
            result["modes"]["redetect"] = redetect(out_path, args.phrase or args.cls,
                                                   box_thr=args.redetect_threshold)
        except Exception as exc:  # noqa: BLE001
            result["errors"]["redetect"] = f"{type(exc).__name__}: {exc}"

    result["summary"] = element_summary(result, args.cls)
    result["ok"] = bool(result["modes"]) and not result["errors"].get("load")
    result["elapsed_s"] = round(time.time() - t0, 2)
    payload = json.dumps(result, ensure_ascii=False)
    if args.json_out:
        Path(args.json_out).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json_out).write_text(payload, encoding="utf-8")
    print(payload)
    return 0


if __name__ == "__main__":
    sys.exit(main())


def _log(msg: str) -> None:
    print(msg, file=sys.stderr, flush=True)