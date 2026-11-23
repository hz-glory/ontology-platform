"""Approval delegation management and recipient resolution (P1-1c).

A delegation transfers *approval decision authority only*: it never grants
execute permissions or tenant membership. Rows are bounded by a time window,
revocable, and resolved inside the approval transaction so a just-expired
delegation cannot be used by a stale request.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session, aliased

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES, MEMBER_ROLES, OPERATOR_ROLES, ActorType
from odp_core.ids import uuid7
from odp_db.models import ApprovalDelegation, Membership, Tenant, User


class ApprovalDelegationError(Exception):
    code = "APPROVAL_DELEGATION_ERROR"
    status_code = 400

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code
        if status_code is not None:
            self.status_code = status_code


@dataclass(frozen=True, slots=True)
class DelegationView:
    id: uuid.UUID
    tenant_id: uuid.UUID
    from_user_id: uuid.UUID
    from_email: str
    from_display_name: str | None
    to_user_id: uuid.UUID
    to_email: str
    to_display_name: str | None
    starts_at: datetime
    ends_at: datetime
    reason: str | None
    revoked_at: datetime | None
    created_at: datetime

    @classmethod
    def from_record(
        cls,
        record: ApprovalDelegation,
        from_user: User,
        to_user: User,
    ) -> DelegationView:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            from_user_id=record.from_user_id,
            from_email=from_user.email,
            from_display_name=from_user.display_name,
            to_user_id=record.to_user_id,
            to_email=to_user.email,
            to_display_name=to_user.display_name,
            starts_at=record.starts_at,
            ends_at=record.ends_at,
            reason=record.reason,
            revoked_at=record.revoked_at,
            created_at=record.created_at,
        )


def active_delegations(
    session: Session,
    tenant_id: uuid.UUID,
    *,
    at: datetime | None = None,
) -> list[ApprovalDelegation]:
    """All currently effective, non-revoked delegations for a tenant."""

    now = at or datetime.now(UTC)
    return list(
        session.scalars(
            select(ApprovalDelegation).where(
                ApprovalDelegation.tenant_id == tenant_id,
                ApprovalDelegation.revoked_at.is_(None),
                ApprovalDelegation.starts_at <= now,
                ApprovalDelegation.ends_at > now,
            )
        )
    )


def delegate_user_ids(
    session: Session,
    tenant_id: uuid.UUID,
    from_user_ids: set[uuid.UUID],
    *,
    at: datetime | None = None,
) -> dict[uuid.UUID, list[uuid.UUID]]:
    """Map original approvers to the delegates who may decide for them."""

    if not from_user_ids:
        return {}
    now = at or datetime.now(UTC)
    rows = session.execute(
        select(ApprovalDelegation.from_user_id, ApprovalDelegation.to_user_id).where(
            ApprovalDelegation.tenant_id == tenant_id,
            ApprovalDelegation.revoked_at.is_(None),
            ApprovalDelegation.starts_at <= now,
            ApprovalDelegation.ends_at > now,
            ApprovalDelegation.from_user_id.in_(from_user_ids),
        )
    ).all()
    mapped: dict[uuid.UUID, list[uuid.UUID]] = {}
    for from_id, to_id in rows:
        mapped.setdefault(from_id, []).append(to_id)
    return mapped


def principal_user_id(
    session: Session,
    principal: Principal,
    *,
    tenant_id: uuid.UUID | None = None,
) -> uuid.UUID | None:
    """Resolve a real user id for a principal; development/API actors have none."""

    if principal.actor_type != ActorType.USER or principal.is_development:
        return None
    if principal.actor_id is not None:
        return principal.actor_id
    if tenant_id is None:
        return None
    return session.scalar(
        select(User.id)
        .join(Membership, Membership.user_id == User.id)
        .where(Membership.tenant_id == tenant_id, User.email == principal.subject)
    )


class ApprovalDelegationService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_delegations(
        self,
        principal: Principal,
        tenant_id: uuid.UUID,
    ) -> list[DelegationView]:
        self._require_tenant(tenant_id)
        require_role(principal, MEMBER_ROLES)
        caller_id = principal_user_id(self.session, principal, tenant_id=tenant_id)
        if caller_id is None:
            return []
        from_alias = aliased(User, name="delegator")
        to_alias = aliased(User, name="delegate")
        statement = (
            select(ApprovalDelegation, from_alias, to_alias)
            .join(from_alias, ApprovalDelegation.from_user_id == from_alias.id)
            .join(to_alias, ApprovalDelegation.to_user_id == to_alias.id)
            .where(ApprovalDelegation.tenant_id == tenant_id)
        )
        if not principal.roles.intersection(MANAGER_ROLES):
            statement = statement.where(ApprovalDelegation.from_user_id == caller_id)
        rows = self.session.execute(statement.order_by(ApprovalDelegation.created_at.desc())).all()
        return [
            DelegationView.from_record(record, from_user, to_user)
            for record, from_user, to_user in rows
        ]

    def create_delegation(
        self,
        principal: Principal,
        tenant_id: uuid.UUID,
        *,
        to_user_id: uuid.UUID,
        starts_at: datetime,
        ends_at: datetime,
        reason: str | None = None,
    ) -> DelegationView:
        self._require_tenant(tenant_id)
        require_role(principal, OPERATOR_ROLES)
        from_user_id = principal_user_id(self.session, principal, tenant_id=tenant_id)
        if from_user_id is None:
            raise ApprovalDelegationError(
                "delegations require a real user session",
                code="APPROVAL_DELEGATION_REAL_USER_REQUIRED",
                status_code=403,
            )
        self._require_member_role(tenant_id, from_user_id, OPERATOR_ROLES)
        self._require_member_role(tenant_id, to_user_id, OPERATOR_ROLES)
        if from_user_id == to_user_id:
            raise ApprovalDelegationError("cannot delegate to yourself")
        now = datetime.now(UTC)
        starts_at = self._as_utc(starts_at)
        ends_at = self._as_utc(ends_at)
        if ends_at <= starts_at:
            raise ApprovalDelegationError("endsAt must be later than startsAt")
        if ends_at <= now:
            raise ApprovalDelegationError("endsAt must be in the future")
        cleaned = reason.strip() if isinstance(reason, str) and reason.strip() else None
        if cleaned and len(cleaned) > 512:
            raise ApprovalDelegationError("reason is too long")
        record = ApprovalDelegation(
            id=uuid7(),
            tenant_id=tenant_id,
            from_user_id=from_user_id,
            to_user_id=to_user_id,
            starts_at=starts_at,
            ends_at=ends_at,
            reason=cleaned,
        )
        self.session.add(record)
        self.session.flush()
        return self._view(record)

    def revoke_delegation(
        self,
        principal: Principal,
        tenant_id: uuid.UUID,
        delegation_id: uuid.UUID,
    ) -> None:
        self._require_tenant(tenant_id)
        require_role(principal, MEMBER_ROLES)
        record = self.session.scalar(
            select(ApprovalDelegation).where(
                ApprovalDelegation.id == delegation_id,
                ApprovalDelegation.tenant_id == tenant_id,
            )
        )
        if record is None:
            raise ApprovalDelegationError(
                "delegation not found",
                code="APPROVAL_DELEGATION_NOT_FOUND",
                status_code=404,
            )
        caller_id = principal_user_id(self.session, principal, tenant_id=tenant_id)
        if caller_id != record.from_user_id and not principal.roles.intersection(MANAGER_ROLES):
            raise ApprovalDelegationError(
                "only the delegating user or a manager can revoke",
                code="APPROVAL_DELEGATION_FORBIDDEN",
                status_code=403,
            )
        if record.revoked_at is None:
            record.revoked_at = datetime.now(UTC)
        self.session.flush()

    def _require_tenant(self, tenant_id: uuid.UUID) -> None:
        if self.session.get(Tenant, tenant_id) is None:
            raise ApprovalDelegationError(
                "tenant not found",
                code="TENANT_NOT_FOUND",
                status_code=404,
            )

    def _require_member_role(self, tenant_id: uuid.UUID, user_id: uuid.UUID, roles: frozenset) -> None:
        membership = self.session.scalar(
            select(Membership).where(
                Membership.tenant_id == tenant_id,
                Membership.user_id == user_id,
                Membership.status == "active",
            )
        )
        if membership is None or membership.role not in {role.value for role in roles}:
            raise ApprovalDelegationError(
                "both users must be active operator+ members",
                code="APPROVAL_DELEGATION_FORBIDDEN",
                status_code=403,
            )

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)

    def _view(self, record: ApprovalDelegation) -> DelegationView:
        from_user = self.session.get(User, record.from_user_id)
        to_user = self.session.get(User, record.to_user_id)
        if from_user is None or to_user is None:
            raise ApprovalDelegationError("delegation user missing", status_code=404)
        return DelegationView.from_record(record, from_user, to_user)
