"""Multi-tenant S3/MinIO-compatible object storage and presigned URL security."""

from __future__ import annotations

import hashlib
import hmac
import os
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Optional

from .config import PRESIGNED_SECRET, PRESIGNED_TTL_S


class PresignedURLError(Exception):
    """Raised when a presigned URL is expired, tampered, or points outside tenant prefix."""


def sanitize_key_part(part: str) -> str:
    """Reject directory traversal and normalize object key path segments."""
    clean = str(part or "").strip().replace("\\", "/")
    if not clean or ".." in clean or clean.startswith("/"):
        raise ValueError(f"Unsafe object key segment: {part!r}")
    return clean


class ObjectStorageService:
    """Local S3/MinIO-compatible prefix store with HMAC-signed presigned URLs."""

    def __init__(self, root_dir: Path, signing_secret: str = PRESIGNED_SECRET):
        self.root_dir = Path(root_dir)
        self.signing_secret = signing_secret
        self.root_dir.mkdir(parents=True, exist_ok=True)
        self.root_resolved = self.root_dir.resolve()

    def build_key(self, tenant_id: str, project_id: str, category: str, filename: str) -> str:
        """Build canonical multi-tenant S3 object key: <tenant>/<project>/<category>/<filename>."""
        t = sanitize_key_part(tenant_id)
        p = sanitize_key_part(project_id)
        c = sanitize_key_part(category)
        f = sanitize_key_part(filename)
        return f"{t}/{p}/{c}/{f}"

    def resolve_path(self, object_key: str) -> Path:
        """Resolve an object key safely inside root_dir."""
        clean = sanitize_key_part(object_key)
        candidate = Path(os.path.abspath(self.root_resolved / clean))
        if not candidate.is_relative_to(self.root_resolved):
            raise ValueError("Path traversal outside object storage root")
        return candidate

    def put_bytes(self, object_key: str, data: bytes) -> str:
        """Atomically write bytes to object storage and return the canonical key."""
        target = self.resolve_path(object_key)
        target.parent.mkdir(parents=True, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{threading.get_ident()}.tmp")
        tmp.write_bytes(data)
        os.replace(tmp, target)
        return object_key

    def get_bytes(self, object_key: str) -> Optional[bytes]:
        """Read object bytes if present."""
        target = self.resolve_path(object_key)
        if not target.is_file():
            return None
        return target.read_bytes()

    def _sign(self, object_key: str, expires: int) -> str:
        msg = f"{object_key}:{expires}".encode("utf-8")
        return hmac.new(self.signing_secret.encode("utf-8"), msg, hashlib.sha256).hexdigest()

    def generate_presigned_url(
        self,
        object_key: str,
        tenant_id: str,
        ttl_s: int = PRESIGNED_TTL_S,
        base_path: str = "/api/v2/storage",
    ) -> dict:
        """Mint a short-lived signed URL scoped strictly to the tenant's prefix."""
        clean_key = sanitize_key_part(object_key)
        if not clean_key.startswith(f"{sanitize_key_part(tenant_id)}/"):
            raise PresignedURLError("Object key does not belong to requesting tenant")
        expires = int(time.time()) + int(ttl_s)
        sig = self._sign(clean_key, expires)
        encoded_key = urllib.parse.quote(clean_key, safe="/")
        url = f"{base_path}/{encoded_key}?expires={expires}&sig={sig}"
        return {"url": url, "object_key": clean_key, "expires": expires, "ttl_s": int(ttl_s)}

    def verify_presigned_access(self, object_key: str, expires: int, sig: str) -> Path:
        """Verify HMAC signature and TTL before serving private tenant media."""
        clean_key = sanitize_key_part(object_key)
        if int(expires) < int(time.time()):
            raise PresignedURLError("Presigned URL expired")
        expected = self._sign(clean_key, int(expires))
        if not hmac.compare_digest(str(sig or ""), expected):
            raise PresignedURLError("Invalid presigned URL signature")
        return self.resolve_path(clean_key)
