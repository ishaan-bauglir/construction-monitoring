"""Unified Enterprise Multi-User Orchestration Runtime Facade."""

from __future__ import annotations

import base64
import io
import json
from pathlib import Path
from typing import Any, Optional

from PIL import Image

from .auth import AuthContext, TenantAccountStore
from .batch_orchestrator import BatchedInferenceOrchestrator
from .bim_gis_service import BIMStateService, GISVectorCacheService
from .config import EnterpriseConfig
from .state_store import ConcurrentProjectStateStore, ProjectEventBus
from .storage import ObjectStorageService


class EnterpriseRuntime:
    """Wires auth, object storage, dynamic H200 batching, ACID state, BIM, and GIS."""

    def __init__(self, cfg: Optional[EnterpriseConfig] = None, **orchestrator_kwargs: Any):
        self.cfg = cfg or EnterpriseConfig()
        self.auth = TenantAccountStore(self.cfg.auth_store_path, jwt_secret=self.cfg.jwt_secret)
        self.storage = ObjectStorageService(self.cfg.object_store_root, signing_secret=self.cfg.presigned_secret)
        self.event_bus = ProjectEventBus()
        self.state_store = ConcurrentProjectStateStore(event_bus=self.event_bus)
        self.gis_cache = GISVectorCacheService()
        self.bim_service = BIMStateService()
        self.orchestrator = BatchedInferenceOrchestrator(
            max_batch_size=orchestrator_kwargs.pop("max_batch_size", self.cfg.max_batch_size),
            collector_timeout_s=orchestrator_kwargs.pop("collector_timeout_s", self.cfg.collector_timeout_s),
            max_queue_backpressure=orchestrator_kwargs.pop("max_queue_backpressure", self.cfg.max_queue_backpressure),
            target_input_size=orchestrator_kwargs.pop("target_input_size", self.cfg.target_input_size),
            render_workers=orchestrator_kwargs.pop("render_workers", self.cfg.render_workers),
            **orchestrator_kwargs,
        )

    def analyze_capture(
        self,
        *,
        ctx: AuthContext,
        project_id: str,
        project_dir: Path,
        filename: str,
        image_bytes: bytes,
        gps: Optional[list[float]] = None,
        chainage: Optional[str] = None,
        date: Optional[str] = None,
        render_overlays: bool = True,
    ) -> dict:
        """Process one user capture through object storage -> H200 batcher -> ACID chainage update."""
        project_dir = Path(project_dir)
        project_meta = {}
        p_file = project_dir / "project.json"
        if p_file.is_file():
            try:
                project_meta = json.loads(p_file.read_text(encoding="utf-8"))
            except Exception:
                pass

        site_type = str(project_meta.get("site_type") or "building")
        taxonomy = project_meta.get("taxonomy") or []
        stem = Path(filename).stem

        # 1. Persist raw upload to tenant-isolated MinIO/S3 prefix AND project uploads/
        raw_key = self.storage.build_key(ctx.tenant_id, project_id, "raw", Path(filename).name)
        self.storage.put_bytes(raw_key, image_bytes)

        uploads_dir = project_dir / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        upload_path = uploads_dir / Path(filename).name
        upload_path.write_bytes(image_bytes)

        # 2. Decode image and submit into dynamic tensor batching queue
        img = Image.open(io.BytesIO(image_bytes))
        fut = self.orchestrator.submit(
            project_id=project_id,
            tenant_id=ctx.tenant_id,
            site_type=site_type,
            stem=stem,
            image=img,
            image_path=upload_path,
            taxonomy=taxonomy,
            output_dir=project_dir / "outputs",
            render_overlays=render_overlays,
        )
        infer_res = fut.result(timeout=60.0)

        # 3. Commit ACID capture & rebuild Chainage Graph (spatial dedup + SSE broadcast)
        chainage_state = self.state_store.commit_capture_result(
            project_dir=project_dir,
            project_id=project_id,
            tenant_id=ctx.tenant_id,
            stem=stem,
            detections=infer_res["detections"],
            gps=gps,
            chainage=chainage,
            date=date,
            uploaded_by=ctx.user_id,
        )

        # 4. Invalidate stale GIS vector cache for this project
        self.gis_cache.invalidate(project_id)

        # 5. Mint presigned URL for the stored raw capture
        presigned = self.storage.generate_presigned_url(raw_key, ctx.tenant_id, ttl_s=self.cfg.presigned_ttl_s)

        return {
            "ok": True,
            "stem": stem,
            "project_id": project_id,
            "tenant_id": ctx.tenant_id,
            "batch_telemetry": {
                "batch_id": infer_res["batch_id"],
                "batch_size": infer_res["batch_size"],
                "tensor_shape": infer_res["tensor_shape"],
                "affinity": infer_res["affinity"],
                "gpu_slot": infer_res["gpu_slot"],
                "vram_est_gb": infer_res["vram_est_gb"],
                "batch_elapsed_ms": infer_res["batch_elapsed_ms"],
                "total_elapsed_ms": infer_res["total_elapsed_ms"],
                "render_queued": infer_res["render_queued"],
            },
            "n_detections": infer_res["n_detections"],
            "detections": infer_res["detections"],
            "chainage_state": chainage_state,
            "presigned_raw": presigned,
        }

    def metrics_snapshot(self) -> dict:
        """Combined orchestrator, GIS cache, and BIM telemetry snapshot."""
        return {
            "orchestrator": self.orchestrator.metrics(),
            "gis_cache": self.gis_cache.stats(),
        }

    def shutdown(self) -> None:
        self.orchestrator.shutdown()


def decode_base64_image(b64_data: str) -> bytes:
    """Decode raw or data-URI base64 image string into bytes."""
    if "," in b64_data and b64_data.lstrip().startswith("data:"):
        b64_data = b64_data.split(",", 1)[1]
    return base64.b64decode(b64_data)
