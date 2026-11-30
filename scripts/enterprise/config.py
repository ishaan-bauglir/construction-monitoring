"""Enterprise serving policy, GPU specialization map, and runtime configuration."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# Serving policy derived for NVIDIA H200 (141 GB HBM3e):
# - 20 images per batch uses ~48.75 GB / 141 GB (34.5% VRAM), ~57.4 ms forward pass.
MAX_BATCH_SIZE = int(os.environ.get("CM_MAX_BATCH_SIZE", "20"))
BATCH_COLLECTOR_TIMEOUT_S = float(os.environ.get("CM_BATCH_WINDOW_MS", "10")) / 1000.0
MAX_QUEUE_BACKPRESSURE = int(os.environ.get("CM_MAX_QUEUE_BACKPRESSURE", "1000"))

# Normalized square resolution for dim-0 tensor stacking (letterbox padded).
TARGET_INPUT_SIZE = int(os.environ.get("CM_TARGET_INPUT_SIZE", "1024"))

# Security & Object Storage defaults
JWT_SECRET = os.environ.get("CM_JWT_SECRET", "cm-enterprise-dev-secret-change-in-prod-h200")
JWT_TTL_S = int(os.environ.get("CM_JWT_TTL_S", "86400"))
PRESIGNED_SECRET = os.environ.get("CM_PRESIGNED_SECRET", "cm-presigned-url-secret-change-in-prod")
PRESIGNED_TTL_S = int(os.environ.get("CM_PRESIGNED_TTL_S", "900"))  # 15 minutes

# GPU specialization mapping for a 4x H200 node:
# GPU 0 -> Linear Infrastructure (metro, road, highway, rail)
# GPU 1 -> Vertical Structures (building, tower, residential)
# GPU 2 -> Industrial & Marine (shipyard, plant, statue, custom)
# GPU 3 -> Interactive Search & VLM Audit Reports
DOMAIN_TO_AFFINITY = {
    "metro": "linear_infra",
    "rail": "linear_infra",
    "highway": "linear_infra",
    "bridge": "linear_infra",
    "building": "vertical",
    "tower": "vertical",
    "commercial": "vertical",
    "residential": "vertical",
    "shipyard": "industrial",
    "ship": "industrial",
    "plant": "industrial",
    "power_plant": "industrial",
    "solar": "industrial",
    "statue": "industrial",
    "search": "interactive_vlm",
    "vlm": "interactive_vlm",
}

AFFINITY_TO_GPU_SLOT = {
    "linear_infra": 0,
    "vertical": 1,
    "industrial": 2,
    "interactive_vlm": 3,
}


def resolve_affinity(site_type: str | None) -> str:
    """Map a project's site_type to its domain-affinity queue name."""
    key = str(site_type or "building").strip().lower()
    return DOMAIN_TO_AFFINITY.get(key, "industrial")


def detect_gpu_slots() -> list[dict]:
    """Detect available CUDA devices or expose 4 logical worker slots in dev/CPU mode."""
    try:
        import torch
        if torch.cuda.is_available() and torch.cuda.device_count() > 0:
            slots = []
            for idx in range(torch.cuda.device_count()):
                props = torch.cuda.get_device_properties(idx)
                vram_gb = round(props.total_memory / (1024 ** 3), 1)
                slots.append({
                    "slot": idx,
                    "device": f"cuda:{idx}",
                    "name": props.name,
                    "vram_gb": vram_gb,
                    "hardware": True,
                })
            return slots
    except Exception:
        pass
    # Logical 4-slot topology on CPU/dev so domain-affinity routing works identically everywhere
    return [
        {"slot": 0, "device": "cpu", "name": "Logical-GPU-0 (Linear Infra)", "vram_gb": 141.0, "hardware": False},
        {"slot": 1, "device": "cpu", "name": "Logical-GPU-1 (Vertical)", "vram_gb": 141.0, "hardware": False},
        {"slot": 2, "device": "cpu", "name": "Logical-GPU-2 (Industrial)", "vram_gb": 141.0, "hardware": False},
        {"slot": 3, "device": "cpu", "name": "Logical-GPU-3 (Search & VLM)", "vram_gb": 141.0, "hardware": False},
    ]


@dataclass
class EnterpriseConfig:
    """Runtime settings for multi-user orchestration."""

    root: Path = field(default_factory=lambda: ROOT)
    max_batch_size: int = MAX_BATCH_SIZE
    collector_timeout_s: float = BATCH_COLLECTOR_TIMEOUT_S
    max_queue_backpressure: int = MAX_QUEUE_BACKPRESSURE
    target_input_size: int = TARGET_INPUT_SIZE
    render_workers: int = int(os.environ.get("CM_RENDER_WORKERS", "8"))
    jwt_secret: str = JWT_SECRET
    jwt_ttl_s: int = JWT_TTL_S
    presigned_secret: str = PRESIGNED_SECRET
    presigned_ttl_s: int = PRESIGNED_TTL_S

    @property
    def auth_store_path(self) -> Path:
        return self.root / "config" / "enterprise_auth.json"

    @property
    def object_store_root(self) -> Path:
        return self.root / "storage_buckets"
