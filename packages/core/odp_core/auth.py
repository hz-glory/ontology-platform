"""Temporary development principal and role checks.

The real authentication boundary arrives in E4. Until then ``AUTH_MODE=dev``
returns a single development owner, and every business service still calls the
same principal/role helpers it will use after JWT/RBAC is added.
"""

from __future__ import annotations

import uuid
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime

from odp_core.enums import ActorType, Role
from odp_core.settings import Settings, get_settings


class AuthenticationError(Exception):
    """The request has no usable principal."""

    code = "AUTH_REQUIRED"
    status_code = 401

    def __init__(self, message: str, *, code: str | None = None) -> None:
        super().__init__(message)
        self.message = message
        if code is not None:
            self.code = code


class AuthorizationError(Exception):
    """The principal is authenticated but lacks the required role."""

    code = "FORBIDDEN"
    status_code = 403

    def __init__(self, message: str, *, required_roles: Collection[Role] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.required_roles = tuple(sorted(role.value for role in required_roles or ()))


@dataclass(frozen=True, slots=True)
class Principal:
    """An authenticated actor scoped to a tenant."""

    subject: str
    actor_type: ActorType
    roles: frozenset[Role]
    tenant_id: uuid.UUID | None = None
    actor_id: uuid.UUID | None = None
    display_name: str | None = None
    is_development: bool = False
    # Tenant group membership names, read from ``group_members`` together
    # with ``roles`` on every request (E3 action permissions execute.groups
    # and approval requiredGroups check these).
    groups: frozenset[str] = frozenset()
    # FDE support grant context (PRD §5.14): set when the principal's tenant
    # access comes from an active support grant instead of a staff membership.
    grant_id: uuid.UUID | None = None
    grant_scopes: frozenset[str] = frozenset()
    grant_expires_at: datetime | None = None
    # API key scopes (PRD §5.12): resolved from ``api_keys.scopes`` so services
    # can distinguish e.g. a data-entry key (``data:write``) from a full
    # ``write`` key at the same operator role level.
    api_key_scopes: frozenset[str] = frozenset()

    def has_role(self, role: Role) -> bool:
        return role in self.roles


def require_role(principal: Principal, allowed: Collection[Role]) -> None:
    """Raise ``AuthorizationError`` when the principal has none of ``allowed``."""

    allowed_roles = frozenset(allowed)
    if not allowed_roles:
        raise ValueError("require_role requires at least one allowed role")
    if principal.roles.isdisjoint(allowed_roles):
        raise AuthorizationError(
            "principal does not have a role required for this operation",
            required_roles=allowed_roles,
        )


def require_role_or_grant_scope(
    principal: Principal, allowed: Collection[Role], scope: str
) -> None:
    """Role check with an FDE support-grant scope alternative (PRD §5.14).

    Support-grant principals carry no staff roles; a matching active-grant
    scope authorizes the operation in place of the role requirement.
    """

    if scope in principal.grant_scopes:
        return
    require_role(principal, allowed)


class ScopeRequiredError(AuthorizationError):
    """API key lacks a required scope (PRD §5.12: 403 ``SCOPE_REQUIRED``)."""

    code = "SCOPE_REQUIRED"

    def __init__(self, message: str, *, required_scopes: Collection[str]) -> None:
        super().__init__(message)
        self.required_scopes = tuple(sorted(required_scopes))


# API-key scope requirements by capability (PRD §5.12): object writes accept
# the dedicated data-entry scope (P1) or the full write scope; action
# execution stays a full-write capability.
OBJECT_WRITE_KEY_SCOPES = frozenset({"write", "data:write"})
ACTION_KEY_SCOPES = frozenset({"write"})


def require_api_key_scope(principal: Principal, allowed: Collection[str]) -> None:
    """Scope check for API-key principals (PRD §5.12 / P1 data entry).

    Non-API-key principals (human JWT, support grants, development) are
    governed by their role/grant checks and pass untouched. API keys must
    carry one of ``allowed`` scopes, e.g. object writes require ``write`` or
    ``data:write`` while action execution requires ``write``.
    """

    if principal.actor_type is not ActorType.API_KEY:
        return
    if principal.api_key_scopes.isdisjoint(frozenset(allowed)):
        raise ScopeRequiredError(
            "api key lacks required scope",
            required_scopes=frozenset(allowed),
        )


def get_development_principal(
    *,
    settings: Settings | None = None,
    tenant_id: uuid.UUID | None = None,
) -> Principal:
    """Return the explicit development owner, or fail closed."""

    resolved = settings or get_settings()
    if resolved.auth_mode != "dev":
        raise AuthenticationError(
            "development principal is disabled; set AUTH_MODE=dev for local use",
            code="AUTH_MODE_DISABLED",
        )
    return Principal(
        subject="development-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        display_name="Development Owner",
        is_development=True,
    )


def current_principal(*, settings: Settings | None = None) -> Principal:
    """Return the request principal.

    E4 replaces this implementation with JWT/session resolution. Callers should
    depend on this function rather than constructing a development principal
    directly.
    """

    return get_development_principal(settings=settings)
