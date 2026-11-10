"""Tenant settings and member administration (D9/E4-T5).

Authorization follows the established pattern: ``require_role`` on the
principal, with roles read per request from ``memberships``. Non-members
 resolve to a 404 that does not leak tenant existence. Removing a member
revokes the sessions they hold under this tenant only, and clears their
group memberships (groups arrive in E4-T6 but the FK cleanup belongs here).
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import delete, func, select, update

from odp_core.auth import AuthenticationError, AuthorizationError, Principal, require_role
from odp_core.enums import (
    MANAGER_ROLES,
    MEMBER_ROLES,
    InvitationStatus,
    MembershipStatus,
    Role,
    SessionStatus,
)
from odp_core.settings import Settings, get_settings
from odp_db.auth_service import AuthService, AuthServiceError
from odp_db.models import AuthSession, Group, GroupMember, Invitation, Membership, Tenant, User


class MemberNotFound(AuthServiceError):
    code = "MEMBER_NOT_FOUND"
    status_code = 404


class TenantNotFound(AuthServiceError):
    code = "TENANT_NOT_FOUND"
    status_code = 404


class LastOwnerProtected(AuthServiceError):
    code = "LAST_OWNER"
    status_code = 409


class SelfRemovalBlocked(AuthServiceError):
    code = "CANNOT_REMOVE_SELF"
    status_code = 409


@dataclass(frozen=True, slots=True)
class TenantView:
    id: uuid.UUID
    slug: str
    name: str
    timezone: str
    locale: str
    created_at: datetime
    role: str | None = None


@dataclass(frozen=True, slots=True)
class MemberView:
    user_id: uuid.UUID
    email: str
    display_name: str | None
    user_status: str
    role: str
    membership_status: str
    joined_at: datetime
    last_seen_at: datetime | None


@dataclass(frozen=True, slots=True)
class InviteIssued:
    """An invitation plus its raw token (shown once to the inviting admin)."""

    invitation: InvitationView
    token: str


@dataclass(frozen=True, slots=True)
class InvitationView:
    """A pending (or recently issued) tenant invitation."""

    id: uuid.UUID
    email: str
    role: str
    status: str
    expires_at: datetime


class TenantService:
    """Session-scoped tenant/member administration."""

    def __init__(self, session: Any, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self._auth = AuthService(session, settings=self.settings)

    # -- tenant reads -------------------------------------------------------------

    def list_tenants(self, principal: Principal) -> list[TenantView]:
        """Tenants where the caller holds an active membership."""

        if principal.is_development:
            require_role(principal, MANAGER_ROLES)
            rows = self.session.scalars(select(Tenant).order_by(Tenant.created_at)).all()
            return [
                TenantView(
                    id=t.id,
                    slug=t.slug,
                    name=t.name,
                    timezone=t.timezone,
                    locale=t.locale,
                    created_at=t.created_at,
                    role=Role.OWNER.value,
                )
                for t in rows
            ]
        if principal.actor_id is None:
            raise AuthenticationError("principal has no user identity", code="USER_REQUIRED")
        pairs = self.session.execute(
            select(Tenant, Membership.role)
            .join(Membership, Membership.tenant_id == Tenant.id)
            .where(
                Membership.user_id == principal.actor_id,
                Membership.status == MembershipStatus.ACTIVE.value,
            )
            .order_by(Membership.joined_at)
        ).all()
        return [
            TenantView(
                id=tenant.id,
                slug=tenant.slug,
                name=tenant.name,
                timezone=tenant.timezone,
                locale=tenant.locale,
                created_at=tenant.created_at,
                role=role,
            )
            for tenant, role in pairs
        ]

    def get_tenant(self, principal: Principal, tenant_id: uuid.UUID) -> TenantView:
        tenant, role = self._tenant_of(principal, tenant_id, roles=MEMBER_ROLES)
        return TenantView(
            id=tenant.id,
            slug=tenant.slug,
            name=tenant.name,
            timezone=tenant.timezone,
            locale=tenant.locale,
            created_at=tenant.created_at,
            role=role,
        )

    def update_tenant(
        self,
        principal: Principal,
        tenant_id: uuid.UUID,
        *,
        name: str | None = None,
        timezone: str | None = None,
        locale: str | None = None,
    ) -> TenantView:
        tenant, role = self._tenant_of(principal, tenant_id, roles=MANAGER_ROLES)
        before = {"name": tenant.name, "timezone": tenant.timezone, "locale": tenant.locale}
        if name is not None:
            if not name.strip():
                raise AuthServiceError("tenant name must not be empty", details=[{"field": "name"}])
            tenant.name = name.strip()
        if timezone is not None:
            tenant.timezone = timezone.strip() or "UTC"
        if locale is not None:
            tenant.locale = locale.strip() or "en"
        self.session.flush()
        self._audit(
            principal,
            tenant_id=tenant.id,
            event_type="tenant.updated",
            resource_type="tenant",
            resource_id=str(tenant.id),
            before=before,
            after={"name": tenant.name, "timezone": tenant.timezone, "locale": tenant.locale},
        )
        return TenantView(
            id=tenant.id,
            slug=tenant.slug,
            name=tenant.name,
            timezone=tenant.timezone,
            locale=tenant.locale,
            created_at=tenant.created_at,
            role=role,
        )

    # -- members ------------------------------------------------------------------

    def list_members(self, principal: Principal, tenant_id: uuid.UUID) -> list[MemberView]:
        self._tenant_of(principal, tenant_id, roles=MEMBER_ROLES)
        rows = self.session.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.tenant_id == tenant_id)
            .order_by(Membership.joined_at)
        ).all()
        last_seen = self._last_seen_by_user(tenant_id)
        return [
            MemberView(
                user_id=user.id,
                email=user.email,
                display_name=user.display_name,
                user_status=user.status,
                role=membership.role,
                membership_status=membership.status,
                joined_at=membership.joined_at,
                last_seen_at=last_seen.get(user.id),
            )
            for membership, user in rows
        ]

    def invite_member(
        self,
        principal: Principal,
        tenant_id: uuid.UUID,
        *,
        email: str,
        role: Role = Role.VIEWER,
    ) -> InviteIssued:
        tenant, _role = self._tenant_of(principal, tenant_id, roles=MANAGER_ROLES)
        raw = self._auth.create_invitation(
            tenant_id=tenant.id,
            email=email,
            role=role,
            invited_by=principal.actor_id,
        )
        invitation = self.session.scalar(
            select(Invitation).where(
                Invitation.tenant_id == tenant.id,
                Invitation.email == self._auth._normalize_email(email),
                Invitation.status == InvitationStatus.PENDING.value,
            )
        )
        assert invitation is not None
        return InviteIssued(
            invitation=self._invitation_view(invitation),
            token=raw,
        )

    def update_member_role(
        self,
        principal: Principal,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
        *,
        role: Role,
    ) -> MemberView:
        self._tenant_of(principal, tenant_id, roles=MANAGER_ROLES)
        membership, user = self._member(tenant_id, user_id)
        before_role = membership.role
        if before_role == Role.OWNER.value and role is not Role.OWNER:
            self._require_other_active_owner(tenant_id, excluding=user_id)
        membership.role = role.value
        membership.status = MembershipStatus.ACTIVE.value
        self.session.flush()
        self._audit(
            principal,
            tenant_id=tenant_id,
            event_type="member.role_changed",
            resource_type="membership",
            resource_id=str(membership.id),
            before={"role": before_role},
            after={"role": role.value, "userId": str(user_id)},
        )
        return self._member_view(membership, user, tenant_id)

    def remove_member(
        self,
        principal: Principal,
        tenant_id: uuid.UUID,
        user_id: uuid.UUID,
    ) -> None:
        self._tenant_of(principal, tenant_id, roles=MANAGER_ROLES)
        if not principal.is_development and principal.actor_id == user_id:
            raise SelfRemovalBlocked("owners cannot remove themselves")
        membership, user = self._member(tenant_id, user_id)
        if membership.role == Role.OWNER.value:
            self._require_other_active_owner(tenant_id, excluding=user_id)

        before = {"userId": str(user_id), "role": membership.role, "email": user.email}
        # Group records reference users directly; clear this tenant's memberships.
        group_ids = [
            row
            for row in self.session.scalars(select(Group.id).where(Group.tenant_id == tenant_id))
        ]
        if group_ids:
            self.session.execute(
                delete(GroupMember).where(
                    GroupMember.group_id.in_(group_ids),
                    GroupMember.user_id == user_id,
                )
            )
        # Sessions this user holds under this tenant die immediately.
        self.session.execute(
            update(AuthSession)
            .where(
                AuthSession.user_id == user_id,
                AuthSession.tenant_id == tenant_id,
                AuthSession.status == SessionStatus.ACTIVE.value,
            )
            .values(status=SessionStatus.REVOKED.value, revoked_at=datetime.now(UTC))
        )
        self.session.execute(
            update(Invitation)
            .where(
                Invitation.tenant_id == tenant_id,
                Invitation.email == user.email,
                Invitation.status == InvitationStatus.PENDING.value,
            )
            .values(status=InvitationStatus.REVOKED.value)
        )
        self.session.execute(delete(Membership).where(Membership.id == membership.id))
        self.session.flush()
        self._audit(
            principal,
            tenant_id=tenant_id,
            event_type="member.removed",
            resource_type="membership",
            resource_id=str(user_id),
            before=before,
        )

    # -- helpers ------------------------------------------------------------------

    def _tenant_of(
        self,
        principal: Principal,
        tenant_id: uuid.UUID,
        *,
        roles: frozenset[Role],
    ) -> tuple[Tenant, str]:
        """Load the tenant for a member; anything else is a uniform 404."""

        tenant = self.session.get(Tenant, tenant_id)
        my_role: str | None
        if principal.is_development:
            require_role(principal, roles)
            if tenant is None:
                raise TenantNotFound("tenant not found")
            my_role = Role.OWNER.value
            return tenant, my_role
        if principal.actor_id is not None:
            my_role = self.session.scalar(
                select(Membership.role).where(
                    Membership.tenant_id == tenant_id,
                    Membership.user_id == principal.actor_id,
                    Membership.status == MembershipStatus.ACTIVE.value,
                )
            )
        else:
            my_role = None
        if tenant is None or my_role is None:
            raise TenantNotFound("tenant not found")
        if Role(my_role) not in roles:
            raise AuthorizationError(
                "principal does not have a role required for this operation",
                required_roles=tuple(roles),
            )
        return tenant, my_role

    def _member(self, tenant_id: uuid.UUID, user_id: uuid.UUID) -> tuple[Membership, User]:
        row = self.session.execute(
            select(Membership, User)
            .join(User, User.id == Membership.user_id)
            .where(Membership.tenant_id == tenant_id, Membership.user_id == user_id)
        ).first()
        if row is None:
            raise MemberNotFound("member not found")
        return row[0], row[1]

    def _member_view(self, membership: Membership, user: User, tenant_id: uuid.UUID) -> MemberView:
        last_seen = self._last_seen_by_user(tenant_id).get(user.id)
        return MemberView(
            user_id=user.id,
            email=user.email,
            display_name=user.display_name,
            user_status=user.status,
            role=membership.role,
            membership_status=membership.status,
            joined_at=membership.joined_at,
            last_seen_at=last_seen,
        )

    def _last_seen_by_user(self, tenant_id: uuid.UUID) -> dict[uuid.UUID, datetime]:
        rows = self.session.execute(
            select(AuthSession.user_id, func.max(AuthSession.last_seen_at))
            .where(
                AuthSession.tenant_id == tenant_id,
                AuthSession.status.in_([SessionStatus.ACTIVE.value, SessionStatus.REVOKED.value]),
            )
            .group_by(AuthSession.user_id)
        ).all()
        return {user_id: seen for user_id, seen in rows if seen is not None}

    def _require_other_active_owner(self, tenant_id: uuid.UUID, excluding: uuid.UUID) -> None:
        others = self.session.scalar(
            select(func.count())
            .select_from(Membership)
            .where(
                Membership.tenant_id == tenant_id,
                Membership.role == Role.OWNER.value,
                Membership.status == MembershipStatus.ACTIVE.value,
                Membership.user_id != excluding,
            )
        )
        if not int(others or 0):
            raise LastOwnerProtected("the last owner cannot be removed or demoted")

    def _invitation_view(self, invitation: Invitation) -> InvitationView:
        return InvitationView(
            id=invitation.id,
            email=invitation.email,
            role=invitation.role,
            status=invitation.status,
            expires_at=invitation.expires_at,
        )

    def _audit(
        self,
        principal: Principal,
        *,
        tenant_id: uuid.UUID,
        event_type: str,
        resource_type: str,
        resource_id: str,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        from odp_db.models import AuditEvent

        self.session.add(
            AuditEvent(
                tenant_id=tenant_id,
                project_id=None,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type=event_type,
                resource_type=resource_type,
                resource_id=resource_id,
                before=before,
                after=after,
                event_metadata=metadata,
            )
        )
