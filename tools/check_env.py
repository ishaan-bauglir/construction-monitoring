"""Environment check for the construction-monitoring pipeline.

Verifies that the ARM64-native stack (torch +cpu win_arm64, transformers, PIL,
numpy, tokenizers, safetensors) imports and runs on this machine, and reports
model-cache and sample-image status. Exits non-zero on any hard failure.

Run:  .venv\\Scripts\\python.exe tools\\check_env.py
"""

from __future__ import annotations

import platform
import struct
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main() -> int:
    print("=" * 64)
    print("construction monitoring - environment check")
    print("=" * 64)

    ok = True

    # ---- interpreter -------------------------------------------------------
    print(f"python        : {sys.version.split()[0]}  ({sys.executable})")
    print(f"pointer size  : {struct.calcsize('P') * 8}-bit")
    machine = platform.machine()
    print(f"machine       : {machine}")
    if "ARM64" not in machine.upper():
        print("WARNING       : not an ARM64 interpreter (x64 emulation?)")

    # ---- torch -------------------------------------------------------------
    try:
        import torch

        print(f"torch         : {torch.__version__}")
        print(f"torch threads : {torch.get_num_threads()} / {torch.get_num_interop_threads()}")
        a = torch.randn(256, 256)
        b = torch.randn(256, 256)
        c = a @ b
        assert c.shape == (256, 256) and torch.isfinite(c).all()
        print("torch matmul  : OK (CPU)")
    except Exception as exc:  # noqa: BLE001
        ok = False
        print(f"torch         : FAILED - {exc}")

    # ---- transformers & friends -------------------------------------------
    try:
        import transformers
        import numpy
        import PIL
        import tokenizers
        import safetensors

        print(f"transformers  : {transformers.__version__}")
        print(f"numpy         : {numpy.__version__}")
        print(f"pillow        : {PIL.__version__}")
        print(f"tokenizers    : {tokenizers.__version__}")
        print(f"safetensors   : {safetensors.__version__}")

        from transformers import AutoModelForZeroShotObjectDetection, AutoProcessor  # noqa: F401
        from transformers import Sam2Model, Sam2Processor  # noqa: F401

        print("HF classes    : AutoModelForZeroShotObjectDetection + Sam2Model/Processor import OK")
    except Exception as exc:  # noqa: BLE001
        ok = False
        print(f"transformers  : FAILED - {exc}")

    # ---- model cache -------------------------------------------------------
    models_dir = ROOT / "models"
    hub_dir = models_dir / "hub"
    if hub_dir.exists():
        snapshots = sorted(hub_dir.glob("models--*"))
        for snap in snapshots:
            print(f"model cache   : {snap.name}")
        if not snapshots:
            print("model cache   : models/hub is empty (run tools/download_models.py)")
    else:
        print("model cache   : missing (run tools/download_models.py)")

    # ---- sample images -----------------------------------------------------
    images_dir = ROOT / "sample_images"
    if images_dir.exists():
        exts = {".jpg", ".jpeg", ".png", ".webp", ".bmp"}
        files = [p for p in sorted(images_dir.iterdir()) if p.suffix.lower() in exts]
        print(f"sample images : {len(files)} file(s) in sample_images/")
        for p in files:
            print(f"                - {p.name} ({p.stat().st_size / 1e6:.2f} MB)")
    else:
        print("sample images : sample_images/ not found")

    print("=" * 64)
    print("RESULT:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
