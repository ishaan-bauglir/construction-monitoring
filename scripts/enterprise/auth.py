"""Multi-tenant JWT authentication, RBAC authorization, and tenant isolation."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from .config import JWT_SECRET, JWT_TTL_S

VALID_ROLES = ("admin", "engineer", "viewer")

# Hierarchical permissions matrix per role
ROLE_PERMISSIONS = {
    "admin": {
        "tenant:manage", "user:invite", "project:create", "project:delete",
        "project:update", "project:read", "capture:upload", "capture:analyze",
        "bim:read", "map:read", "media:read",
    },
    "engineer": {
        "project:create", "project:update", "project:read",
        "capture:upload", "capture:analyze",
        "bim:read", "map:read", "media:read",
    },
    "viewer": {
        "project:read", "bim:read", "map:read", "media:read",
    },
}


class AuthenticationError(Exception):
    """Raised when credentials or JWT tokens are invalid or expired."""


class AuthorizationError(Exception):
    """Raised when a user lacks RBAC permission or tries cross-tenant access."""


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    pad = "=" * (-len(encoded) % 4)
    return base64.urlsafe_b64decode((encoded + pad).encode("ascii"))


def hash_password(password: str, salt: Optional[str] = None) -> str:
    """Hash a plaintext password using salted PBKDF2-HMAC-SHA256."""
    if not password or len(password) < 4:
        raise ValueError("Password must be at least 4 characters")
    salt_hex = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120_000
    ).hex()
    return f"pbkdf2_sha256${salt_hex}${digest}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Verify a password against a stored PBKDF2 hash in constant time."""
    try:
        alg, salt_hex, expected_hex = stored_hash.split("$", 2)
        if alg != "pbkdf2_sha256":
            return False
        candidate = hashlib.pbkdf2_hmac(
            "sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120_000
        ).hex()
        return hmac.compare_digest(candidate, expected_hex)
    except Exception:
        return False


def create_access_token(
    user_id: str,
    tenant_id: str,
    role: str,
    secret: str = JWT_SECRET,
    ttl_s: int = JWT_TTL_S,
) -> str:
    """Mint a signed HS256 JWT embedding user_id, tenant_id, and role."""
    if role not in VALID_ROLES:
        raise ValueError(f"Unsupported role: {role}")
    now = int(time.time())
    header = {"alg": "HS256", "typ": "JWT"}
    payload = {
        "sub": user_id,
        "user_id": user_id,
        "tenant_id": tenant_id,
        "role": role,
        "iat": now,
        "exp": now + int(ttl_s),
    }
    h_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    p_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{h_b64}.{p_b64}.{_b64url_encode(sig)}"


def verify_token(token: str, secret: str = JWT_SECRET) -> "AuthContext":
    """Validate an HS256 JWT signature and expiration, returning AuthContext."""
    if not token or not isinstance(token, str):
        raise AuthenticationError("Missing token")
    token = token.strip()
    if token.lower().startswith("bearer "):
        token = token[7:].strip()
    parts = token.split(".")
    if len(parts) != 3:
        raise AuthenticationError("Malformed JWT")
    h_b64, p_b64, sig_b64 = parts
    signing_input = f"{h_b64}.{p_b64}".encode("ascii")
    expected_sig = hmac.new(secret.encode("utf-8"), signing_input, hashlib.sha256).digest()
    try:
        actual_sig = _b64url_decode(sig_b64)
    except Exception as exc:
        raise AuthenticationError("Invalid JWT signature encoding") from exc
    if not hmac.compare_digest(actual_sig, expected_sig):
        raise AuthenticationError("Invalid JWT signature")
    try:
        payload = json.loads(_b64url_decode(p_b64).decode("utf-8"))
    except Exception as exc:
        raise AuthenticationError("Invalid JWT payload") from exc
    if int(payload.get("exp", 0)) < int(time.time()):
        raise AuthenticationError("JWT token expired")
    role = payload.get("role")
    if role not in VALID_ROLES:
        raise AuthenticationError("Invalid role in token")
    return AuthContext(
        user_id=str(payload["user_id"]),
        tenant_id=str(payload["tenant_id"]),
        role=role,
        exp=int(payload["exp"]),
    )


@dataclass(frozen=True)
class AuthContext:
    """Verified identity extracted from JWT."""

    user_id: str
    tenant_id: str
    role: str
    exp: int

    def has_permission(self, permission: str) -> bool:
        return permission in ROLE_PERMISSIONS.get(self.role, set())


class TenantAccountStore:
    """Thread-safe multi-tenant organization, user, and project ACL repository."""

    def __init__(self, store_path: Path, jwt_secret: str = JWT_SECRET):
        self.store_path = Path(store_path)
        self.jwt_secret = jwt_secret
        self._lock = threading.RLock()
        self._state = self._load()

    def _default_state(self) -> dict:
        return {
            "tenants": {
                "default-org": {
                    "id": "default-org",
                    "name": "Default Enterprise Org",
                    "created_at": time.time(),
                }
            },
            "users": {},        # email -> user dict
            "project_acls": {}, # project_id -> tenant_id
        }

    def _load(self) -> dict:
        if self.store_path.is_file():
            try:
                data = json.loads(self.store_path.read_text(encoding="utf-8"))
                if isinstance(data, dict) and "tenants" in data and "users" in data:
                    data.setdefault("project_acls", {})
                    return data
            except Exception:
                pass
        return self._default_state()

    def _save_unlocked(self) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.store_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self._state, indent=2), encoding="utf-8")
        os.replace(tmp, self.store_path)

    def register_tenant_and_admin(
        self, org_name: str, admin_email: str, password: str, tenant_id: Optional[str] = None
    ) -> dict:
        """Create a new isolated tenant organization and its initial admin user."""
        email = admin_email.strip().lower()
        if "@" not in email:
            raise ValueError("Valid email address required")
        with self._lock:
            if email in self._state["users"]:
                raise ValueError(f"User already exists: {email}")
            tid = tenant_id or f"org_{secrets.token_hex(4)}"
            if tid in self._state["tenants"] and tenant_id is not None:
                raise ValueError(f"Tenant already exists: {tid}")
            uid = f"usr_{secrets.token_hex(4)}"
            self._state["tenants"][tid] = {
                "id": tid,
                "name": org_name.strip() or tid,
                "created_at": time.time(),
            }
            self._state["users"][email] = {
                "id": uid,
                "email": email,
                "tenant_id": tid,
                "role": "admin",
                "password_hash": hash_password(password),
                "created_at": time.time(),
            }
            self._save_unlocked()
            token = create_access_token(uid, tid, "admin", secret=self.jwt_secret)
            return {
                "tenant_id": tid,
                "org_name": self._state["tenants"][tid]["name"],
                "user_id": uid,
                "email": email,
                "role": "admin",
                "access_token": token,
            }

    def create_user(
        self, actor: AuthContext, email: str, password: str, role: str = "engineer"
    ) -> dict:
        """Invite/add a user inside the actor's tenant (requires tenant:manage)."""
        if not actor.has_permission("tenant:manage"):
            raise AuthorizationError("Only admins can create users within a tenant")
        if role not in VALID_ROLES:
            raise ValueError(f"Invalid role {role!r}; must be one of {VALID_ROLES}")
        norm_email = email.strip().lower()
        with self._lock:
            if norm_email in self._state["users"]:
                raise ValueError(f"User already exists: {norm_email}")
            uid = f"usr_{secrets.token_hex(4)}"
            self._state["users"][norm_email] = {
                "id": uid,
                "email": norm_email,
                "tenant_id": actor.tenant_id,
                "role": role,
                "password_hash": hash_password(password),
                "created_at": time.time(),
            }
            self._save_unlocked()
            return {
                "user_id": uid,
                "email": norm_email,
                "tenant_id": actor.tenant_id,
                "role": role,
            }

    def authenticate(self, email: str, password: str) -> dict:
        """Verify email + password and issue a fresh JWT access token."""
        norm_email = email.strip().lower()
        with self._lock:
            user = self._state["users"].get(norm_email)
        if not user or not verify_password(password, user["password_hash"]):
            raise AuthenticationError("Invalid email or password")
        token = create_access_token(
            user["id"], user["tenant_id"], user["role"], secret=self.jwt_secret
        )
        return {
            "access_token": token,
            "token_type": "bearer",
            "user_id": user["id"],
            "tenant_id": user["tenant_id"],
            "role": user["role"],
            "email": norm_email,
        }

    def assign_project_tenant(self, project_id: str, tenant_id: str) -> None:
        """Bind a project slug to an owning tenant_id."""
        with self._lock:
            self._state["project_acls"][project_id] = tenant_id
            self._save_unlocked()

    def get_project_tenant(self, project_id: str) -> str:
        """Return owning tenant_id for a project (defaults to default-org for legacy projects)."""
        with self._lock:
            return self._state["project_acls"].get(project_id, "default-org")

    def authorize(
        self,
        token: str,
        permission: str,
        project_id: Optional[str] = None,
    ) -> AuthContext:
        """Enforce JWT validity, RBAC permission, and cross-tenant isolation."""
        ctx = verify_token(token, secret=self.jwt_secret)
        if not ctx.has_permission(permission):
            raise AuthorizationError(
                f"Role {ctx.role!r} lacks required permission {permission!r}"
            )
        if project_id is not None:
            owner_tenant = self.get_project_tenant(project_id)
            if owner_tenant != ctx.tenant_id:
                raise AuthorizationError(
                    f"Cross-tenant access denied: tenant {ctx.tenant_id!r} cannot access project {project_id!r}"
                )
        return ctx
