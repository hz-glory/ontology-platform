"""Shared enumerations for API, database, and worker code."""

from __future__ import annotations

from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    BUILDER = "builder"
    OPERATOR = "operator"
    VIEWER = "viewer"
    AUDITOR = "auditor"


BUILDER_ROLES: frozenset[Role] = frozenset({Role.OWNER, Role.ADMIN, Role.BUILDER})
OPERATOR_ROLES: frozenset[Role] = BUILDER_ROLES | {Role.OPERATOR}
MEMBER_ROLES: frozenset[Role] = OPERATOR_ROLES | {Role.VIEWER, Role.AUDITOR}
MANAGER_ROLES: frozenset[Role] = frozenset({Role.OWNER, Role.ADMIN})


class UserStatus(StrEnum):
    PENDING_VERIFICATION = "pending_verification"
    ACTIVE = "active"
    DISABLED = "disabled"


class AuthTokenType(StrEnum):
    EMAIL_VERIFICATION = "email_verification"
    PASSWORD_RESET = "password_reset"


class ProjectStatus(StrEnum):
    ACTIVE = "active"
    ARCHIVED = "archived"


class ActorType(StrEnum):
    USER = "user"
    API_KEY = "api_key"
    FDE_SUPPORT = "fde_support"
    SYSTEM = "system"
    DEVELOPMENT = "development"


class OntologyVersionStatus(StrEnum):
    DRAFT = "draft"
    PUBLISHED = "published"
    ARCHIVED = "archived"


class EmailTemplate(StrEnum):
    VERIFY_EMAIL = "verify_email"
    RESET_PASSWORD = "reset_password"
    INVITATION = "invitation"
