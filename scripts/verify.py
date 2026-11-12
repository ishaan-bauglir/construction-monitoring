"""SigLIP2 zero-shot verification of detection crops (CPU-friendly).

Grounding DINO sometimes labels a region with a plausible-but-wrong class
(e.g. a slab soffit -> "wall", a column edge -> "slab"). This module scores each
detection crop with a small SigLIP2 model against a short list of per-class
captions plus shared distractor captions ("the open sky", "the ground", ...).
Detections whose own class caption scores below `min_class_score` are dropped
or flagged, and every verdict is recorded in the instance JSON for review.

Sigmoid-then-normalize is the recommended scoring for SigLIP/SigLIP2.
"""

from __future__ import annotations

import os
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]

DEFAULT_DISTRACTORS = [
    "the open sky",
    "the dirt ground",
    "a paved asphalt road",
    "green vegetation and trees",
    "a pile of loose gravel or rubble",
    "a person walking",
    "overhead factory ceiling, lighting fixtures, metal rafters and pipes",
    "concrete factory floor, support stands, yellow jacks and empty space",
    "cables, hoses and power cords",
]


class CropVerifier:
    """Scores detection crops against per-class captions with SigLIP2."""

    def __init__(self, model_id: str, device: str = "cpu", batch_size: int = 128):
        os.environ.setdefault("HF_HOME", str(ROOT / "models"))
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        import torch
        from transformers import AutoModelForZeroShotImageClassification

        self.torch = torch
        self.device = device
        # Use high batch size (128+) on CUDA to process all crops in 1-2 rapid parallel forward passes
        if str(device).startswith("cuda") and batch_size < 128:
            batch_size = 128
        self.batch_size = int(batch_size)
        print(f"[models] siglip2 verifier: {model_id}")
        self.processor = self._build_processor(model_id)
        self.model = (
            AutoModelForZeroShotImageClassification.from_pretrained(model_id)
            .to(device)
            .eval()
        )
        torch.set_grad_enabled(False)

    @staticmethod
    def _build_processor(model_id: str):
        """AutoProcessor on transformers 5.x fails for SigLIP2: it builds the
        text tokenizer through AutoTokenizer, whose registry does not know the
        `siglip` model type ("Unrecognized configuration class ... to build an
        AutoTokenizer"). Fall back to constructing the image processor and the
        SigLIP2 tokenizer directly and stitching them together."""
        from transformers import AutoProcessor

        try:
            return AutoProcessor.from_pretrained(model_id)
        except Exception as exc:  # noqa: BLE001 - fallback path below
            print(f"[models] AutoProcessor unavailable ({type(exc).__name__}); "
                  "building SigLIP2 processor manually")
        from transformers import AutoImageProcessor, BatchEncoding

        tok = None
        try:
            from transformers.models.siglip2.tokenization_siglip2 import Siglip2Tokenizer

            tok = Siglip2Tokenizer.from_pretrained(model_id)
        except Exception as exc2:  # noqa: BLE001
            print(f"[models] Siglip2Tokenizer unavailable ({type(exc2).__name__}), "
                  "trying AutoTokenizer")
            from transformers import AutoTokenizer

            tok = AutoTokenizer.from_pretrained(model_id)
        imgp = AutoImageProcessor.from_pretrained(model_id)
        print(f"[models] manual processor: {type(imgp).__name__} + {type(tok).__name__}")

        class _ManualSiglipProcessor:
            """Minimal Siglip2Processor stand-in: tokenize text + process images."""

            def __init__(self):
                self.tokenizer = tok
                self.image_processor = imgp

            def __call__(self, images=None, text=None, return_tensors="pt",
                         padding="max_length", **kw):
                merged = dict(imgp(images=images, return_tensors=return_tensors))
                enc = tok(text, return_tensors=return_tensors, padding=padding,
                          truncation=True)
                for k in ("input_ids", "attention_mask"):
                    if k in enc:
                        merged[k] = enc[k]
                return BatchEncoding(merged)

        return _ManualSiglipProcessor()

    # ------------------------------------------------------------------ #

    @staticmethod
    def _crop(image, box_xyxy, pad: float = 0.06):
        x1, y1, x2, y2 = box_xyxy
        w, h = x2 - x1, y2 - y1
        px, py = w * pad, h * pad
        x1c = max(0, int(x1 - px))
        y1c = max(0, int(y1 - py))
        x2c = min(image.width, int(x2 + px))
        y2c = min(image.height, int(y2 + py))
        if x2c - x1c < 8 or y2c - y1c < 8:
            return None
        return image.crop((x1c, y1c, x2c, y2c))

    def score_crops(self, crops: list, labels: list[str]) -> np.ndarray:
        """Return (N, L) normalized probabilities for crops x labels."""
        torch = self.torch
        out = np.zeros((len(crops), len(labels)), dtype=np.float32)
        for i in range(0, len(crops), self.batch_size):
            batch = crops[i : i + self.batch_size]
            inputs = self.processor(
                images=batch,
                text=labels,
                return_tensors="pt",
                padding="max_length",
            ).to(self.device)
            logits = self.model(**inputs).logits_per_image  # (N, L)
            probs = torch.sigmoid(logits.float())
            probs = probs / probs.sum(dim=-1, keepdim=True).clamp_min(1e-6)
            out[i : i + len(batch)] = probs.cpu().numpy()
        return out

    def verify(
        self,
        image,
        dets: list[dict],
        class_captions: dict[str, list[str]],
        min_class_score: float = 0.08,
        action: str = "flag",
    ) -> int:
        """Annotate `dets` in place with verify info; return number dropped.

        class_captions maps class name -> list of captions. Classes missing
        from the map get a default caption "a photo of <class name>".
        action: "flag" keeps everything (verdict recorded), "drop" removes
        detections whose class score is below min_class_score.
        """
        if not dets:
            return 0

        labels: list[str] = []
        owner: list[str | None] = []
        for cls, caps in class_captions.items():
            for cap in caps:
                labels.append(cap)
                owner.append(cls)
        for d in DEFAULT_DISTRACTORS:
            # Skip distractor if it conflicts with any active class name
            d_lower = d.lower()
            if any(cls_name.lower() in d_lower for cls_name in class_captions.keys()):
                continue
            labels.append(d)
            owner.append(None)

        idx: list[int] = []
        crops = []
        for i, det in enumerate(dets):
            crop = self._crop(image, det["box_xyxy"])
            if crop is not None:
                crops.append(crop)
                idx.append(i)
        if not crops:
            return 0

        probs = self.score_crops(crops, labels)
        dropped = 0
        for row, di in enumerate(idx):
            scores = probs[row]
            best = int(np.argmax(scores))
            cls = dets[di].get("class", "")
            own_indices = [k for k, o in enumerate(owner) if o == cls]
            own_score = float(scores[own_indices].max()) if own_indices else 0.0

            top_cls = owner[best]
            top_sc = float(scores[best])

            # Universal high-confidence semantic reclassification across all user classes:
            if top_cls is not None and top_cls != cls and (top_sc > own_score + 0.10):
                prev_cls = cls
                cls = top_cls
                dets[di]["class"] = top_cls
                dets[di]["reclassified_from"] = prev_cls
                # Update visual prompt to the verified user class prompt
                winning_caption = labels[best]
                if winning_caption.startswith("a photo of "):
                    dets[di]["prompt"] = winning_caption[len("a photo of "):]
                # Successfully verified and reclassified to user class: clean any flags
                if "flags" in dets[di]:
                    dets[di]["flags"] = [f for f in dets[di]["flags"] if f not in ("low_score", "verify_weak", "verify_soft")]
                own_score = top_sc

            # If the winning prediction is a DISTRACTOR (top_cls is None, not in user classes), drop it:
            if top_cls is None and top_sc > own_score:
                dets[di]["_drop"] = True
                dropped += 1

            dets[di]["verify"] = {
                "top": labels[best],
                "top_owner": owner[best],
                "top_score": round(float(scores[best]), 4),
                "class_score": round(own_score, 4),
            }
            if action == "drop" and own_score < min_class_score:
                dets[di]["_drop"] = True
                dropped += 1
        return dropped


def build_class_captions(classes: list[dict]) -> dict[str, list[str]]:
    """Per-class caption list: explicit 'verify' field or a sensible default."""
    caps: dict[str, list[str]] = {}
    for c in classes:
        if c.get("verify"):
            caps[c["name"]] = list(c["verify"])
        else:
            caps[c["name"]] = [f"a photo of a {c['name']}"]
    return caps
