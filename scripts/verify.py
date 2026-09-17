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
    "the ground",
    "a paved road",
    "green vegetation",
    "a construction site overview",
    "a pile of rubble",
    "a concrete pavement",
    "a construction vehicle",
    "a person",
    "a scaffolding structure",
]


class CropVerifier:
    """Scores detection crops against per-class captions with SigLIP2."""

    def __init__(self, model_id: str, device: str = "cpu", batch_size: int = 16):
        os.environ.setdefault("HF_HOME", str(ROOT / "models"))
        os.environ.setdefault("HF_HUB_OFFLINE", "1")
        import torch
        from transformers import AutoModelForZeroShotImageClassification, AutoProcessor

        self.torch = torch
        self.device = device
        self.batch_size = int(batch_size)
        print(f"[models] siglip2 verifier: {model_id}")
        self.processor = AutoProcessor.from_pretrained(model_id)
        self.model = (
            AutoModelForZeroShotImageClassification.from_pretrained(model_id)
            .to(device)
            .eval()
        )
        torch.set_grad_enabled(False)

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
            cls = dets[di]["class"]
            own = [j for j, o in enumerate(owner) if o == cls]
            own_score = float(scores[own].max()) if own else 0.0
            dets[di]["verify"] = {
                "top": labels[best],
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
