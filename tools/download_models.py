r"""Download the model checkpoints used by the pipeline into the local HF cache.

Keeps everything inside the project (HF_HOME -> <root>/models) and skips the
large redundant .pt/.bin originals - the .safetensors files are enough.

Models:
  gdino-tiny    IDEA-Research/grounding-dino-tiny               (default detector)
  gdino-base    IDEA-Research/grounding-dino-base               (more accurate, ~2x slower)
  mm-gdino-tiny openmmlab-community/mm_grounding_dino_tiny_...  (better on dense/thin objects)
  mm-gdino-base openmmlab-community/mm_grounding_dino_base_...
  sam2-tiny     facebook/sam2.1-hiera-tiny                      (segmentation)
  siglip2-base  google/siglip2-base-patch16-224                 (crop verification)

Run (pick the line for YOUR platform - this file is shared by both):
  .venv/Scripts/python.exe tools/download_models.py     # Windows
  .venv/bin/python       tools/download_models.py      # Linux
  .venv/bin/python       tools/download_models.py --models gdino-base,siglip2-base
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

DET_FILES = [
    "config.json",
    "model.safetensors",
    "preprocessor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "vocab.txt",
    "added_tokens.json",
]

SAM2_FILES = [
    "config.json",
    "model.safetensors",
    "preprocessor_config.json",
    "processor_config.json",
    "video_preprocessor_config.json",
]

SIGLIP_FILES = [
    "config.json",
    "model.safetensors",
    "preprocessor_config.json",
]

VLM_MOONDREAM_FILES = [
    "config.json",
    "model.safetensors",
    "generation_config.json",
    "preprocessor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "tokenizer.model",
    # trust_remote_code needs the repo's own code: hf_moondream.py plus the
    # modelling files. A snapshot without them cannot be loaded at all.
    "*.py",
]

VLM_SMOLVLM_FILES = [
    "config.json",
    "model.safetensors",
    "generation_config.json",
    "preprocessor_config.json",
    "processor_config.json",
    "tokenizer.json",
    "tokenizer_config.json",
    "special_tokens_map.json",
    "chat_template.json",
]

REPOS = {
    "gdino-tiny": ("IDEA-Research/grounding-dino-tiny", DET_FILES, None),
    "gdino-base": ("IDEA-Research/grounding-dino-base", DET_FILES, None),
    "mm-gdino-tiny": ("openmmlab-community/mm_grounding_dino_tiny_o365v1_goldg", DET_FILES, None),
    "mm-gdino-base": ("openmmlab-community/mm_grounding_dino_base_o365v1_goldg_v3det", DET_FILES, None),
    "sam2-tiny": ("facebook/sam2.1-hiera-tiny", SAM2_FILES, None),
    "siglip2-base": ("google/siglip2-base-patch16-224", SIGLIP_FILES, None),
    # Vision-language models for the Element Inspector's "Deep describe":
    #   vlm-moondream  ~3.7 GB fp16, best answers;   vlm-smolvlm  ~1 GB fallback
    "vlm-moondream": ("vikhyatk/moondream2", VLM_MOONDREAM_FILES, "2025-01-09"),
    "vlm-smolvlm": ("HuggingFaceTB/SmolVLM2-500M-Video-Instruct", VLM_SMOLVLM_FILES, None),
}

DEFAULT_MODELS = ",".join(REPOS.keys())


def human(nbytes: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if nbytes < 1024 or unit == "GB":
            return f"{nbytes:.1f} {unit}"
        nbytes /= 1024.0
    return f"{nbytes:.1f} GB"


def main() -> int:
    ap = argparse.ArgumentParser(description="download model checkpoints into ./models")
    ap.add_argument("--models", default=DEFAULT_MODELS,
                    help=f"comma-separated subset of: {', '.join(REPOS)}")
    args = ap.parse_args()

    tags = [t.strip() for t in args.models.split(",") if t.strip()]
    unknown = [t for t in tags if t not in REPOS]
    if unknown:
        print(f"Unknown model tag(s): {', '.join(unknown)}")
        print(f"Available: {', '.join(REPOS)}")
        return 2

    os.environ.setdefault("HF_HOME", str(ROOT / "models"))
    os.environ.pop("HF_HUB_OFFLINE", None)  # downloads need network

    from huggingface_hub import snapshot_download

    print(f"HF_HOME = {os.environ['HF_HOME']}")
    failed = False
    for tag in tags:
        repo_id, files, revision = REPOS[tag]
        print(f"\nDownloading {tag} -> {repo_id} ...")
        try:
            path = snapshot_download(repo_id=repo_id, allow_patterns=files,
                                     revision=revision)
            total = sum(f.stat().st_size for f in Path(path).rglob("*") if f.is_file())
            print(f"  -> {path}  ({human(total)})")
        except Exception as exc:  # noqa: BLE001
            failed = True
            print(f"  FAILED: {exc}")

    print("\nDONE" if not failed else "\nSOME DOWNLOADS FAILED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
