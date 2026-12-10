"""Tenant API keys: programmatic credentials with read/write scopes.

Keys are stored hash-only; the raw secret is returned exactly once at
creation. Scopes map onto roles at request time (``read`` → viewer,
``write`` → operator, write implies read) so every existing role gate
keeps working unchanged. API keys can never act as owner/admin and are
not allowed to manage keys themselves.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.models import ApiKey, AuditEvent

API_KEY_PREFIX = "odp_"
SCOPE_ROLES: dict[str, frozenset[Role]] = {
    "read": frozenset({Role.VIEWER}),
    "write": frozenset({Role.OPERATOR, Role.VIEWER}),
    # Data-entry scope (PRD §5.12 P1 "Agent 数据录入"): object writes only.
    # Action execution stays a ``write`` capability — see the
    # ``require_api_key_scope`` gates in object/action services.
    "data:write": frozenset({Role.OPERATOR, Role.VIEWER}),
    # FDE automation key: can read/edit ontology drafts and submit publish
    # proposals, but never publish (MANAGER_ROLES) — see §5.13 builder profile.
    "ontology:write": frozenset({Role.BUILDER, Role.VIEWER}),
}
VALID_SCOPES = tuple(SCOPE_ROLES)


class ApiKeyServiceError(Exception):
    status_code = 400
    code = "API_KEY_ERROR"

    def __init__(self, message: str, *, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class ApiKeyInvalid(ApiKeyServiceError):
    status_code = 401
    code = "API_KEY_INVALID"

    def __init__(self) -> None:
        super().__init__("api key is invalid")


class ApiKeyRevoked(ApiKeyServiceError):
    status_code = 401
    code = "API_KEY_REVOKED"

    def __init__(self, key_prefix: str) -> None:
        super().__init__("api key has been revoked", details=[{"keyPrefix": key_prefix}])


class ApiKeyExpired(ApiKeyServiceError):
    status_code = 401
    code = "API_KEY_EXPIRED"

    def __init__(self, key_prefix: str) -> None:
        super().__init__("api key has expired", details=[{"keyPrefix": key_prefix}])


class ApiKeyManagementForbidden(ApiKeyServiceError):
    status_code = 403
    code = "API_KEY_MANAGEMENT_FORBIDDEN"

    def __init__(self) -> None:
        super().__init__(
            "api keys cannot manage api keys; use a human owner or admin session"
        )


class ApiKeyService:
    def __init__(self, session: Any) -> None:
        self.session = session

    # -- creation / listing / revocation ---------------------------------------

    def create_key(
        self,
        *,
        tenant_id: uuid.UUID,
        principal: Principal,
        name: str,
        scopes: list[str],
        expires_at: datetime | None = None,
    ) -> tuple[ApiKey, str]:
        """Create a key; returns ``(record, raw_secret)`` — the raw secret is
        shown exactly once and only the SHA-256 hash is persisted."""

        if principal.actor_type == ActorType.API_KEY:
            raise ApiKeyManagementForbidden()
        normalized = _validate_scopes(scopes)
        clean_name = name.strip()
        if not clean_name or len(clean_name) > 120:
            raise ApiKeyServiceError("name is required (max 120 chars)")

        raw = f"{API_KEY_PREFIX}{secrets.token_hex(20)}"
        key = ApiKey(
            tenant_id=tenant_id,
            created_by_user_id=principal.actor_id if principal.actor_type == ActorType.USER else None,
            name=clean_name,
            key_hash=_hash(raw),
            key_prefix=raw[: len(API_KEY_PREFIX) + 8],
            scopes=normalized,
            status="active",
            expires_at=expires_at,
        )
        self.session.add(key)
        self.session.flush()
        self._audit(
            tenant_id=tenant_id,
            actor_type=principal.actor_type.value,
            event_type="apikey.created",
            resource_id=str(key.id),
            after={"name": clean_name, "scopes": normalized, "keyPrefix": key.key_prefix},
        )
        return key, raw

    def list_keys(self, tenant_id: uuid.UUID) -> list[ApiKey]:
        return list(
            self.session.scalars(
                select(ApiKey)
                .where(ApiKey.tenant_id == tenant_id)
                .order_by(ApiKey.created_at.desc())
            )
        )

    def revoke_key(
        self,
        *,
        tenant_id: uuid.UUID,
        principal: Principal,
        key_id: uuid.UUID,
    ) -> ApiKey:
        if principal.actor_type == ActorType.API_KEY:
            raise ApiKeyManagementForbidden()
        key = self._get(tenant_id, key_id)
        if key.status == "active":
            key.status = "revoked"
            self._audit(
                tenant_id=tenant_id,
                actor_type=principal.actor_type.value,
                event_type="apikey.revoked",
                resource_id=str(key.id),
                after={"keyPrefix": key.key_prefix},
            )
            self.session.flush()
        return key

    # -- request resolution ------------------------------------------------------

    def resolve_api_key(self, raw: str) -> Principal:
        """Resolve an ``X-API-Key`` value into a scoped principal."""

        key_hash = _hash(raw)
        key = self.session.scalar(select(ApiKey).where(ApiKey.key_hash == key_hash))
        if key is None or not hmac.compare_digest(key.key_hash, key_hash):
            raise ApiKeyInvalid()
        if key.status != "active":
            raise ApiKeyRevoked(key.key_prefix)
        if key.expires_at is not None and key.expires_at <= datetime.now(UTC):
            raise ApiKeyExpired(key.key_prefix)

        key.last_used_at = datetime.now(UTC)
        # committed here: read-only requests never hit a router-level commit
        self.session.commit()

        roles: set[Role] = set()
        for scope in key.scopes:
            roles.update(SCOPE_ROLES.get(scope, frozenset()))
        return Principal(
            subject=f"apikey:{key.name}",
            actor_type=ActorType.API_KEY,
            roles=frozenset(roles),
            tenant_id=key.tenant_id,
            actor_id=key.id,
            display_name=key.name,
            is_development=False,
            api_key_scopes=frozenset(key.scopes),
        )

    # -- internals ---------------------------------------------------------------

    def _get(self, tenant_id: uuid.UUID, key_id: uuid.UUID) -> ApiKey:
        key = self.session.scalar(
            select(ApiKey).where(ApiKey.id == key_id, ApiKey.tenant_id == tenant_id)
        )
        if key is None:
            raise ApiKeyServiceError("api key not found", details=[{"apiKeyId": str(key_id)}])
        return key

    def _audit(
        self,
        *,
        tenant_id: uuid.UUID,
        actor_type: str,
        event_type: str,
        resource_id: str,
        after: dict[str, Any],
    ) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=tenant_id,
                project_id=None,
                actor_type=actor_type,
                event_type=event_type,
                resource_type="api_key",
                resource_id=resource_id,
                before=None,
                after=after,
                event_metadata=None,
            )
        )


def _validate_scopes(scopes: list[str]) -> list[str]:
    unique = list(dict.fromkeys(scopes))
    if not unique:
        raise ApiKeyServiceError("at least one scope is required")
    unknown = [scope for scope in unique if scope not in VALID_SCOPES]
    if unknown:
        raise ApiKeyServiceError(
            "unknown scope",
            details=[{"unknownScopes": unknown, "validScopes": list(VALID_SCOPES)}],
        )
    return unique


def _hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()
