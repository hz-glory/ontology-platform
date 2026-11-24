"""SCIM 2.0 user provisioning and tenant-scoped bearer tokens."""

from __future__ import annotations

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES, ActorType, Role
from odp_core.ids import uuid7
from odp_db.models import AuditEvent, Membership, ScimToken, User


class ScimError(Exception):
    def __init__(self, status: int, scim_type: str, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.scim_type = scim_type
        self.detail = detail


@dataclass(frozen=True, slots=True)
class ScimTokenView:
    id: uuid.UUID
    name: str
    prefix: str
    last_used_at: Any
    revoked_at: Any
    created_at: Any

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "name": self.name,
            "prefix": self.prefix,
            "lastUsedAt": self.last_used_at.isoformat() if self.last_used_at else None,
            "revokedAt": self.revoked_at.isoformat() if self.revoked_at else None,
            "createdAt": self.created_at.isoformat(),
        }


@dataclass(frozen=True, slots=True)
class ScimUserView:
    id: uuid.UUID
    user_name: str
    display_name: str | None
    active: bool
    role: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "schemas": ["urn:ietf:params:scim:schemas:core:2.0:User"],
            "id": str(self.id),
            "userName": self.user_name,
            "displayName": self.display_name,
            "active": self.active,
            "userType": self.role,
            "emails": [{"value": self.user_name, "primary": True}],
            "meta": {
                "resourceType": "User",
                "location": f"/scim/v2/Users/{self.id}",
            },
        }


def _digest(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _view_token(record: ScimToken) -> ScimTokenView:
    return ScimTokenView(
        id=record.id,
        name=record.name,
        prefix=record.prefix,
        last_used_at=record.last_used_at,
        revoked_at=record.revoked_at,
        created_at=record.created_at,
    )


def _view_user(user: User, membership: Membership) -> ScimUserView:
    return ScimUserView(
        id=user.id,
        user_name=user.email,
        display_name=user.display_name,
        active=membership.status == "active" and user.status == "active",
        role=membership.role,
    )


class ScimService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # -- token management --------------------------------------------------

    def create_token(
        self,
        tenant_id: uuid.UUID,
        name: str,
        principal: Principal,
    ) -> tuple[ScimTokenView, str]:
        require_role(principal, MANAGER_ROLES)
        clean_name = name.strip()
        if not clean_name:
            raise ScimError(400, "invalidValue", "name is required")
        raw = f"scim_{secrets.token_urlsafe(32)}"
        record = ScimToken(
            id=uuid7(),
            tenant_id=tenant_id,
            name=clean_name[:120],
            token_hash=_digest(raw),
            prefix=raw[:12],
            created_by_user_id=principal.actor_id,
        )
        self.session.add(record)
        self._audit(tenant_id, principal, "scim.token_created", str(record.id), {"name": clean_name})
        self.session.commit()
        return _view_token(record), raw

    def list_tokens(self, tenant_id: uuid.UUID, principal: Principal) -> tuple[ScimTokenView, ...]:
        require_role(principal, MANAGER_ROLES)
        rows = self.session.scalars(
            select(ScimToken).where(ScimToken.tenant_id == tenant_id).order_by(ScimToken.created_at.desc())
        ).all()
        return tuple(_view_token(row) for row in rows)

    def revoke_token(
        self,
        tenant_id: uuid.UUID,
        token_id: uuid.UUID,
        principal: Principal,
    ) -> ScimTokenView:
        require_role(principal, MANAGER_ROLES)
        record = self.session.scalar(
            select(ScimToken).where(ScimToken.id == token_id, ScimToken.tenant_id == tenant_id)
        )
        if record is None:
            raise ScimError(404, "notFound", "SCIM token not found")
        if record.revoked_at is None:
            from datetime import UTC, datetime

            record.revoked_at = datetime.now(UTC)
        self._audit(tenant_id, principal, "scim.token_revoked", str(record.id), {"name": record.name})
        self.session.commit()
        return _view_token(record)

    def resolve_token(self, raw: str) -> uuid.UUID:
        record = self.session.scalar(
            select(ScimToken).where(
                ScimToken.token_hash == _digest(raw),
                ScimToken.revoked_at.is_(None),
            )
        )
        if record is None:
            raise ScimError(401, "invalidToken", "invalid or revoked SCIM bearer token")
        from datetime import UTC, datetime

        record.last_used_at = datetime.now(UTC)
        self.session.commit()
        return record.tenant_id

    # -- Users -------------------------------------------------------------

    def list_users(
        self,
        tenant_id: uuid.UUID,
        *,
        user_name: str | None = None,
        start_index: int = 1,
        count: int = 50,
    ) -> tuple[tuple[ScimUserView, ...], int]:
        statement = (
            select(User, Membership)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.tenant_id == tenant_id)
        )
        if user_name:
            statement = statement.where(User.email == user_name)
        rows = self.session.execute(statement.order_by(User.email)).all()
        views = tuple(_view_user(user, membership) for user, membership in rows)
        start = max(1, start_index)
        size = min(200, max(1, count))
        return views[start - 1 : start - 1 + size], len(views)

    def get_user(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> ScimUserView:
        row = self._membership(tenant_id, user_id)
        if row is None:
            raise ScimError(404, "notFound", "SCIM user not found")
        user, membership = row
        return _view_user(user, membership)

    def upsert_user(
        self,
        tenant_id: uuid.UUID,
        payload: dict[str, Any],
    ) -> ScimUserView:
        from datetime import UTC, datetime

        email = self._email(payload)
        display_name = payload.get("displayName")
        if display_name is not None and not isinstance(display_name, str):
            raise ScimError(400, "invalidValue", "displayName must be a string")
        role = self._role(payload)
        active = payload.get("active", True)
        if not isinstance(active, bool):
            raise ScimError(400, "invalidValue", "active must be a boolean")

        user = self.session.scalar(select(User).where(User.email == email))
        created_user = user is None
        if user is None:
            user = User(id=uuid7(), email=email, status="active", email_verified_at=datetime.now(UTC))
            self.session.add(user)
            self.session.flush()
        if display_name is not None:
            user.display_name = display_name[:255]

        membership = self.session.scalar(
            select(Membership).where(Membership.tenant_id == tenant_id, Membership.user_id == user.id)
        )
        created_membership = membership is None
        if membership is None:
            membership = Membership(
                id=uuid7(), tenant_id=tenant_id, user_id=user.id, role=role.value
            )
            self.session.add(membership)
        else:
            membership.role = role.value
        membership.status = "active" if active else "disabled"
        user.status = "active" if active else "disabled"
        self.session.flush()
        system = Principal(subject="scim", actor_type=ActorType.SYSTEM, roles=frozenset(), tenant_id=tenant_id)
        self._audit(
            tenant_id,
            system,
            "scim.user.created" if created_user or created_membership else "scim.user.updated",
            str(user.id),
            {"userName": email, "role": role.value, "active": active},
        )
        self.session.commit()
        return _view_user(user, membership)

    def patch_user(
        self,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        payload: dict[str, Any],
    ) -> ScimUserView:
        from datetime import UTC, datetime

        row = self._membership(tenant_id, user_id)
        if row is None:
            raise ScimError(404, "notFound", "SCIM user not found")
        user, membership = row
        if "userName" in payload:
            raise ScimError(400, "immutable", "userName cannot be changed")
        if "displayName" in payload:
            value = payload["displayName"]
            if not isinstance(value, str):
                raise ScimError(400, "invalidValue", "displayName must be a string")
            user.display_name = value[:255]
        if "active" in payload:
            active = payload["active"]
            if not isinstance(active, bool):
                raise ScimError(400, "invalidValue", "active must be a boolean")
            membership.status = "active" if active else "disabled"
            user.status = "active" if active else "disabled"
        if "userType" in payload:
            membership.role = self._role(payload).value
        membership.joined_at = membership.joined_at or datetime.now(UTC)
        self.session.flush()
        system = Principal(subject="scim", actor_type=ActorType.SYSTEM, roles=frozenset(), tenant_id=tenant_id)
        self._audit(
            tenant_id,
            system,
            "scim.user.updated",
            str(user.id),
            {"active": membership.status == "active", "role": membership.role},
        )
        self.session.commit()
        return _view_user(user, membership)

    def deactivate_user(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> None:
        row = self._membership(tenant_id, user_id)
        if row is None:
            raise ScimError(404, "notFound", "SCIM user not found")
        user, membership = row
        membership.status = "disabled"
        user.status = "disabled"
        self.session.flush()
        system = Principal(subject="scim", actor_type=ActorType.SYSTEM, roles=frozenset(), tenant_id=tenant_id)
        self._audit(tenant_id, system, "scim.user.deactivated", str(user.id), {"userName": user.email})
        self.session.commit()

    def _membership(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> tuple[User, Membership] | None:
        row = self.session.execute(
            select(User, Membership).join(Membership, Membership.user_id == User.id).where(
                User.id == user_id, Membership.tenant_id == tenant_id
            )
        ).one_or_none()
        return row if row is not None else None

    @staticmethod
    def _email(payload: dict[str, Any]) -> str:
        value = payload.get("userName")
        if not isinstance(value, str) or "@" not in value or not value.strip():
            raise ScimError(400, "invalidValue", "userName must be an email address")
        return value.strip().lower()

    @staticmethod
    def _role(payload: dict[str, Any]) -> Role:
        value = payload.get("userType") or payload.get("urn:odp:role") or "viewer"
        if not isinstance(value, str):
            raise ScimError(400, "invalidValue", "userType must be a string")
        try:
            return Role(value)
        except ValueError as exc:
            raise ScimError(400, "invalidValue", f"unknown tenant role: {value}") from exc

    def _audit(
        self,
        tenant_id: uuid.UUID,
        principal: Principal,
        event_type: str,
        resource_id: str,
        after: dict[str, Any],
    ) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=tenant_id,
                project_id=None,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type=event_type,
                resource_type="scim_user",
                resource_id=resource_id,
                before=None,
                after=after,
                event_metadata=None,
            )
        )
