"""FDE support grants (PRD §5.14).

A customer owner/admin grants a Forward Deployed Engineer time-boxed,
scoped access to a project: ``project:read``, ``ontology:write_draft``,
``data:import``, ``actions:execute``, ``audit:read``. The FDE joins through
the regular invitation flow with a viewer membership tied to the grant;
``auth_service`` resolves ``fde_support`` principals from active grants.
Publishing, member administration, and API keys stay owner/admin-only
(the viewer role fails those checks naturally).

Revocation/expiry deactivates the grant membership and kills the FDE's
sessions for the tenant, so API and UI reject immediately.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update

from odp_core.auth import Principal, require_role
from odp_core.enums import (
    MANAGER_ROLES,
    SUPPORT_GRANT_MAX_DAYS,
    SUPPORT_GRANT_SCOPES,
    ActorType,
    InvitationStatus,
    MembershipStatus,
    Role,
    SessionStatus,
)
from odp_db.auth_service import AuthService
from odp_db.models import (
    AuthSession,
    Invitation,
    Membership,
    Project,
    SupportGrant,
    Tenant,
    User,
)


class SupportGrantError(Exception):
    code = "SUPPORT_GRANT_ERROR"
    status_code = 400
    details: list[dict[str, Any]] = []

    def __init__(self, message: str, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        if details is not None:
            self.details = details


class SupportGrantNotFound(SupportGrantError):
    code = "SUPPORT_GRANT_NOT_FOUND"
    status_code = 404


class SupportGrantConflict(SupportGrantError):
    code = "SUPPORT_GRANT_CONFLICT"


@dataclass(frozen=True, slots=True)
class SupportGrantView:
    id: uuid.UUID
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    email: str
    user_id: uuid.UUID | None
    scopes: list[str]
    expires_at: datetime
    status: str
    created_at: datetime
    revoked_at: datetime | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "tenantId": str(self.tenant_id),
            "projectId": str(self.project_id),
            "email": self.email,
            "userId": str(self.user_id) if self.user_id else None,
            "scopes": list(self.scopes),
            "expiresAt": self.expires_at.isoformat(),
            "status": self.status,
            "createdAt": self.created_at.isoformat(),
            "revokedAt": self.revoked_at.isoformat() if self.revoked_at else None,
        }


@dataclass(frozen=True, slots=True)
class SupportGrantCreated:
    grant: SupportGrantView
    # Returned when the FDE had no account yet and an invitation was issued.
    invite_token: str | None = None


def _system_principal() -> Principal:
    return Principal(subject="odp-system", actor_type=ActorType.SYSTEM, roles=frozenset())


def _grant_view(grant: SupportGrant) -> SupportGrantView:
    return SupportGrantView(
        id=grant.id,
        tenant_id=grant.tenant_id,
        project_id=grant.project_id,
        email=grant.email,
        user_id=grant.user_id,
        scopes=list(grant.scopes or []),
        expires_at=grant.expires_at,
        status=grant.status,
        created_at=grant.created_at,
        revoked_at=grant.revoked_at,
    )


def _expire_one(session: Any, grant: SupportGrant, status: str) -> None:
    """Expire/terminate one grant: deactivate its membership, kill sessions."""

    now = datetime.now(UTC)
    grant.status = status
    if status == "revoked":
        grant.revoked_at = now
    if grant.user_id is not None:
        session.execute(
            update(Membership)
            .where(Membership.grant_id == grant.id)
            .values(status=MembershipStatus.DISABLED.value)
        )
        session.execute(
            update(AuthSession)
            .where(
                AuthSession.user_id == grant.user_id,
                AuthSession.tenant_id == grant.tenant_id,
                AuthSession.status == SessionStatus.ACTIVE.value,
            )
            .values(status=SessionStatus.REVOKED.value, revoked_at=now)
        )
    session.execute(
        update(Invitation)
        .where(
            Invitation.tenant_id == grant.tenant_id,
            Invitation.email == grant.email,
            Invitation.status == InvitationStatus.PENDING.value,
        )
        .values(status=InvitationStatus.REVOKED.value)
    )


def expire_due_support_grants(session: Any) -> int:
    """Auto-expire active grants past their ``expires_at``; worker sweep."""

    system = _system_principal()
    now = datetime.now(UTC)
    due = session.scalars(
        select(SupportGrant).where(
            SupportGrant.status == "active",
            SupportGrant.expires_at <= now,
        )
    ).all()
    for grant in due:
        _expire_one(session, grant, "expired")
        session.add(
            _audit(
                system,
                tenant_id=grant.tenant_id,
                event_type="support_grant.expired",
                resource_id=str(grant.id),
                after={"status": "expired", "email": grant.email},
            )
        )
    if due:
        session.flush()
    return len(due)


def active_grant_for_user(
    session: Any, user_id: uuid.UUID, tenant_id: uuid.UUID | None
) -> SupportGrant | None:
    """The active, unexpired grant backing a user's tenant access, if any."""

    if tenant_id is None:
        return None
    return session.scalar(
        select(SupportGrant).where(
            SupportGrant.tenant_id == tenant_id,
            SupportGrant.user_id == user_id,
            SupportGrant.status == "active",
            SupportGrant.expires_at > datetime.now(UTC),
        )
    )


def _audit(
    principal: Principal,
    *,
    tenant_id: uuid.UUID,
    event_type: str,
    resource_id: str,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
) -> Any:
    from odp_db.models import AuditEvent

    return AuditEvent(
        tenant_id=tenant_id,
        project_id=None,
        actor_type=principal.actor_type.value,
        actor_id=principal.actor_id,
        event_type=event_type,
        resource_type="support_grant",
        resource_id=resource_id,
        before=before,
        after=after,
        grant_id=principal.grant_id,
    )


class SupportGrantService:
    """Grant lifecycle: create (with invite), list, revoke; expiry is swept."""

    def __init__(self, session: Any, auth: AuthService | None = None) -> None:
        self.session = session
        self._auth = auth

    def _require_tenant_manager(
        self, principal: Principal, tenant_id: uuid.UUID
    ) -> Tenant:
        require_role(principal, MANAGER_ROLES)
        tenant = self.session.get(Tenant, tenant_id)
        if tenant is None or (
            principal.tenant_id is not None and principal.tenant_id != tenant_id
        ):
            raise SupportGrantNotFound("tenant not found")
        return tenant

    def create_grant(
        self,
        principal: Principal,
        tenant_id: uuid.UUID,
        *,
        email: str,
        scopes: list[str],
        days: int,
        project_id: uuid.UUID,
    ) -> SupportGrantCreated:
        """Grant scoped access; invites the FDE when no account exists yet."""

        tenant = self._require_tenant_manager(principal, tenant_id)
        normalized = email.strip().lower()
        if not normalized or "@" not in normalized:
            raise SupportGrantError(
                "a valid FDE email is required", details=[{"field": "email"}]
            )
        if not scopes:
            raise SupportGrantError(
                "at least one scope is required", details=[{"field": "scopes"}]
            )
        unknown = sorted(set(scopes) - SUPPORT_GRANT_SCOPES)
        if unknown:
            raise SupportGrantError(
                "unknown scopes",
                details=[{"field": "scopes", "unknown": unknown}],
            )
        if not isinstance(days, int) or isinstance(days, bool) or not 1 <= days <= SUPPORT_GRANT_MAX_DAYS:
            raise SupportGrantError(
                f"days must be between 1 and {SUPPORT_GRANT_MAX_DAYS}",
                details=[{"field": "days"}],
            )
        project = self.session.scalar(
            select(Project).where(
                Project.id == project_id, Project.tenant_id == tenant_id
            )
        )
        if project is None:
            raise SupportGrantError(
                "project not found in this tenant", details=[{"field": "projectId"}]
            )

        user = self.session.scalar(select(User).where(User.email == normalized))
        invite_token: str | None = None
        prior_membership: Membership | None = None
        if user is not None:
            prior_membership = self.session.scalar(
                select(Membership).where(
                    Membership.tenant_id == tenant_id,
                    Membership.user_id == user.id,
                )
            )
            if prior_membership is not None and prior_membership.status == (
                MembershipStatus.ACTIVE.value
            ):
                raise SupportGrantConflict(
                    "this email is already a tenant member; grants apply to "
                    "external FDE accounts only",
                    details=[{"field": "email"}],
                )

        now = datetime.now(UTC)
        grant = SupportGrant(
            tenant_id=tenant_id,
            project_id=project_id,
            user_id=user.id if user is not None else None,
            email=normalized,
            scopes=list(scopes),
            expires_at=now + timedelta(days=days),
            status="active",
            created_by=principal.actor_id,
        )
        self.session.add(grant)
        self.session.flush()

        if user is not None:
            if prior_membership is not None:
                # A disabled membership from a previous grant/revocation: the
                # unique (tenant, user) constraint forbids a second row.
                prior_membership.role = Role.VIEWER.value
                prior_membership.status = MembershipStatus.ACTIVE.value
                prior_membership.grant_id = grant.id
                prior_membership.joined_at = now
            else:
                self.session.add(
                    Membership(
                        tenant_id=tenant_id,
                        user_id=user.id,
                        role=Role.VIEWER.value,
                        status=MembershipStatus.ACTIVE.value,
                        grant_id=grant.id,
                    )
                )
        else:
            invite_token = self._invite_fde(principal, tenant, grant)

        self.session.add(
            _audit(
                principal,
                tenant_id=tenant_id,
                event_type="support_grant.created",
                resource_id=str(grant.id),
                after={
                    "email": normalized,
                    "scopes": list(scopes),
                    "expiresAt": grant.expires_at.isoformat(),
                    "projectId": str(project_id),
                },
            )
        )
        self.session.flush()
        return SupportGrantCreated(grant=_grant_view(grant), invite_token=invite_token)

    def _invite_fde(self, principal: Principal, tenant: Tenant, grant: SupportGrant) -> str:
        auth = self._auth
        if auth is None:
            from odp_db.auth_service import AuthService  # noqa: PLC0415

            auth = AuthService(self.session)
        return auth.create_invitation(
            tenant_id=tenant.id,
            email=grant.email,
            role=Role.VIEWER,
            invited_by=principal.actor_id,
            tenant_name=tenant.name,
        )

    def list_grants(
        self, principal: Principal, tenant_id: uuid.UUID
    ) -> list[SupportGrantView]:
        self._require_tenant_manager(principal, tenant_id)
        rows = self.session.scalars(
            select(SupportGrant)
            .where(SupportGrant.tenant_id == tenant_id)
            .order_by(SupportGrant.created_at.desc())
        ).all()
        return [_grant_view(grant) for grant in rows]

    def revoke_grant(
        self,
        principal: Principal,
        tenant_id: uuid.UUID,
        grant_id: uuid.UUID,
    ) -> SupportGrantView:
        self._require_tenant_manager(principal, tenant_id)
        grant = self.session.scalar(
            select(SupportGrant).where(
                SupportGrant.id == grant_id, SupportGrant.tenant_id == tenant_id
            )
        )
        if grant is None:
            raise SupportGrantNotFound("support grant not found")
        if grant.status != "active":
            raise SupportGrantError(
                "grant is not active", details=[{"status": grant.status}]
            )
        before = {"status": grant.status}
        _expire_one(self.session, grant, "revoked")
        grant.revoked_by = principal.actor_id
        self.session.add(
            _audit(
                principal,
                tenant_id=tenant_id,
                event_type="support_grant.revoked",
                resource_id=str(grant.id),
                before=before,
                after={"status": "revoked", "email": grant.email},
            )
        )
        self.session.flush()
        return _grant_view(grant)
