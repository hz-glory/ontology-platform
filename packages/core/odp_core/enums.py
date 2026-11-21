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


class GrantScope(StrEnum):
    """FDE support-grant scopes (PRD §5.14); resolved onto fde_support principals."""

    PROJECT_READ = "project:read"
    ONTOLOGY_WRITE_DRAFT = "ontology:write_draft"
    DATA_IMPORT = "data:import"
    ACTIONS_EXECUTE = "actions:execute"
    AUDIT_READ = "audit:read"


SUPPORT_GRANT_SCOPES: frozenset[str] = frozenset(scope.value for scope in GrantScope)
SUPPORT_GRANT_MAX_DAYS = 30


class UserStatus(StrEnum):
    PENDING_VERIFICATION = "pending_verification"
    ACTIVE = "active"
    DISABLED = "disabled"


class AuthTokenType(StrEnum):
    EMAIL_VERIFICATION = "email_verification"
    PASSWORD_RESET = "password_reset"
    INVITATION = "invitation"
    MFA_CHALLENGE = "mfa_challenge"


class MembershipStatus(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"


class SessionStatus(StrEnum):
    ACTIVE = "active"
    REVOKED = "revoked"
    EXPIRED = "expired"


class InvitationStatus(StrEnum):
    PENDING = "pending"
    ACCEPTED = "accepted"
    REVOKED = "revoked"
    EXPIRED = "expired"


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


class ActionExecutionStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    PENDING_APPROVAL = "pending_approval"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class ActionApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"


class ActionApprovalDecision(StrEnum):
    APPROVE = "approve"
    REJECT = "reject"


class EmailTemplate(StrEnum):
    VERIFY_EMAIL = "verify_email"
    RESET_PASSWORD = "reset_password"
    INVITATION = "invitation"
