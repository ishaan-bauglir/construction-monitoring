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


def pull_ollama_model(model_name: str, host: str = "http://127.0.0.1:11434") -> bool:
    """Pull an Ollama model via the Ollama REST API or CLI."""
    import shutil
    import subprocess
    import urllib.request

    print(f"\nChecking Ollama model: {model_name} on {host} ...")
    # Check if already present
    try:
        req = urllib.request.Request(f"{host.rstrip('/')}/api/tags")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            installed = [m.get("name", "") for m in data.get("models", []) if isinstance(m, dict)]
            if any(model_name.lower() in m.lower() for m in installed):
                print(f"  -> Model '{model_name}' is already installed in Ollama.")
                return True
    except Exception:
        pass

    # Try ollama CLI first if available
    if shutil.which("ollama"):
        try:
            print(f"  Running: ollama pull {model_name}")
            p = subprocess.run(["ollama", "pull", model_name], check=False)
            if p.returncode == 0:
                print(f"  -> Successfully pulled '{model_name}'.")
                return True
        except Exception as exc:
            print(f"  ollama cli error: {exc}")

    # Fall back to Ollama HTTP API /api/pull
    try:
        print(f"  Requesting pull via {host}/api/pull for {model_name}...")
        req = urllib.request.Request(
            f"{host.rstrip('/')}/api/pull",
            data=json.dumps({"name": model_name, "stream": False}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST"
        )
        with urllib.request.urlopen(req, timeout=600) as resp:
            print(f"  -> Successfully pulled '{model_name}' via HTTP API.")
            return True
    except Exception as exc:
        print(f"  Could not pull {model_name} from Ollama: {exc}")
        return False


def main() -> int:
    ap = argparse.ArgumentParser(description="download model checkpoints into ./models")
    ap.add_argument("--models", default=DEFAULT_MODELS,
                    help=f"comma-separated subset of: {', '.join(REPOS)}")
    ap.add_argument("--vlm", action="store_true",
                    help="also ensure appropriate local Ollama VLM is pulled (Qwen2.5-VL on GPU, Moondream on CPU)")
    ap.add_argument("--skip-hf", action="store_true",
                    help="skip HuggingFace checkpoints and only process VLM/Ollama")
    args = ap.parse_args()

    tags = [t.strip() for t in args.models.split(",") if t.strip()]
    unknown = [t for t in tags if t not in REPOS]
    if unknown and not args.skip_hf:
        print(f"Unknown model tag(s): {', '.join(unknown)}")
        print(f"Available: {', '.join(REPOS)}")
        return 2

    os.environ.setdefault("HF_HOME", str(ROOT / "models"))
    os.environ.pop("HF_HUB_OFFLINE", None)  # downloads need network

    from huggingface_hub import snapshot_download

    print(f"HF_HOME = {os.environ['HF_HOME']}")
    failed = False
    if not args.skip_hf:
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

    if args.vlm:
        sys.path.insert(0, str(ROOT / "scripts"))
        try:
            import describe_element as de
            import runtime_env as RT
            vlm_name, is_gpu = de.resolve_local_vlm_model()
            host = RT.load_config().get("ollama_host") or "http://127.0.0.1:11434"
            print(f"\nHardware-adaptive VLM target: {vlm_name} (GPU mode: {is_gpu})")
            ok_vlm = pull_ollama_model(vlm_name, host=host)
            if not ok_vlm:
                failed = True
        except Exception as exc:
            print(f"  Failed checking/pulling Ollama VLM: {exc}")
            failed = True

    print("\nDONE" if not failed else "\nSOME DOWNLOADS FAILED")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
