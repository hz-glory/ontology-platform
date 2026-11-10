"""Password authentication: registration, login, sessions, and token rotation.

Scope (D9/E4-T2): password ``register``/``login``, opaque refresh tokens with
rotation, logout, session listing/revocation, and JWT access-token issuance.
The API `` dépendence`` boundary switch (``AUTH_MODE=jwt``) and the tenant/member
management APIs arrive in E4-T4/T5; this service already returns the principal
resolution those tasks will wire in.
"""

from __future__ import annotations

import hashlib
import re
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt as pyjwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from email_validator import EmailNotValidError, validate_email
from sqlalchemy import func, select

from odp_core.auth import AuthenticationError, Principal
from odp_core.enums import ActorType, MembershipStatus, Role, SessionStatus, UserStatus
from odp_core.settings import Settings, get_settings
from odp_db.models import (
    AuthSession,
    LoginAttempt,
    Membership,
    Project,
    Tenant,
    User,
)

_SESSION_AUDIT_RESOURCE = "session"


class AuthServiceError(Exception):
    """Base class: carries a stable API error code and HTTP status."""

    code = "AUTH_SERVICE_ERROR"
    status_code = 400

    def __init__(self, message: str, *, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class EmailAlreadyExists(AuthServiceError):
    code = "EMAIL_ALREADY_EXISTS"
    status_code = 409


class TenantSlugTaken(AuthServiceError):
    code = "TENANT_SLUG_TAKEN"
    status_code = 409


class InvalidCredentials(AuthServiceError):
    code = "INVALID_CREDENTIALS"
    status_code = 401

    def __init__(self) -> None:
        super().__init__("email or password is incorrect")  # unified wording, no enumeration


class AccountDisabled(AuthServiceError):
    code = "ACCOUNT_DISABLED"
    status_code = 403


class AuthRateLimited(AuthServiceError):
    code = "RATE_LIMITED"
    status_code = 429


class WeakPassword(AuthServiceError):
    code = "WEAK_PASSWORD"
    status_code = 422


class InvalidEmail(AuthServiceError):
    code = "INVALID_EMAIL"
    status_code = 422


class InvalidRefreshToken(AuthServiceError):
    code = "REFRESH_TOKEN_INVALID"
    status_code = 401

    def __init__(self) -> None:
        super().__init__("refresh token is invalid, expired, or revoked")  # unified wording


@dataclass(frozen=True, slots=True)
class SessionIssued:
    """A freshly minted session: tokens plus resolved tenant context."""

    access_token: str
    refresh_token: str
    access_expires_in: int
    session_id: uuid.UUID
    user_id: uuid.UUID
    tenant_id: uuid.UUID | None
    roles: frozenset[Role]


_RAND_TOKEN_BYTES = 32


def _sha256_hex(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _slugify(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", raw.strip().lower()).strip("-")
    return slug


class AuthService:
    """Session-scoped password authentication service."""

    hasher: PasswordHasher = PasswordHasher()

    def __init__(self, session: Any, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()

    # -- registration ---------------------------------------------------------

    def register(
        self,
        *,
        email: str,
        password: str,
        tenant_name: str,
        tenant_slug: str | None = None,
        display_name: str | None = None,
    ) -> SessionIssued:
        normalized = self._normalize_email(email)
        self._validate_password(password)
        self._require_email_available(normalized)

        slug = _slugify(tenant_slug or tenant_name)
        slug = self._unique_tenant_slug(slug)
        tenant = Tenant(slug=slug, name=tenant_name.strip() or normalized)
        project = Project(tenant=tenant, slug="main", name="Main project")
        user = User(
            email=normalized,
            display_name=display_name or tenant_name.strip() or normalized.split("@")[0],
            status=UserStatus.PENDING_VERIFICATION.value,
        )
        user.password_hash = self.hasher.hash(password)
        membership = Membership(
            tenant=tenant,
            user=user,
            role=Role.OWNER.value,
            status=MembershipStatus.ACTIVE.value,
        )
        self.session.add_all([tenant, project, user, membership])
        self.session.flush()

        issued = self._issue_session(user, tenant_id=tenant.id, audit=True)
        self._audit(
            tenant_id=tenant.id,
            event_type="user.registered",
            resource_type="user",
            resource_id=str(user.id),
            after={"email": user.email, "tenantId": str(tenant.id)},
        )
        self._audit(
            tenant_id=tenant.id,
            event_type="tenant.created",
            resource_type="tenant",
            resource_id=str(tenant.id),
            after={"slug": tenant.slug},
        )
        return issued

    def _normalize_email(self, email: str) -> str:
        try:
            checked = validate_email(email, check_deliverability=False)
        except EmailNotValidError as exc:
            raise InvalidEmail(str(exc)) from exc
        return checked.normalized

    def _validate_password(self, password: str) -> None:
        if len(password) < self.settings.password_min_length:
            raise WeakPassword(
                f"password must be at least {self.settings.password_min_length} characters"
            )

    def _require_email_available(self, email: str) -> None:
        existing = self.session.scalar(select(User.id).where(User.email == email))
        if existing is not None:
            raise EmailAlreadyExists("email already exists")

    def _unique_tenant_slug(self, slug: str) -> str:
        if not slug:
            slug = "tenant"
        clash = self.session.scalar(select(Tenant.id).where(Tenant.slug == slug))
        if clash is not None:
            raise TenantSlugTaken(
                f"tenant slug {slug!r} is already taken",
                details=[{"field": "tenantSlug", "slug": slug}],
            )
        return slug

    # -- login / refresh / logout ---------------------------------------------

    def login(
        self,
        *,
        email: str,
        password: str,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> SessionIssued:
        normalized = self._normalize_email(email)
        self._enforce_rate_limit(normalized, ip)

        user = self.session.scalar(select(User).where(User.email == normalized))
        password_ok = False
        if user is not None and user.password_hash is not None:
            password_ok = self._verify_password(user, password)

        self.session.add(LoginAttempt(email=normalized, ip=ip, success=password_ok))
        if not password_ok or user is None:
            raise InvalidCredentials()
        if user.status == UserStatus.DISABLED.value:
            raise AccountDisabled("account is disabled")

        tenant_id = self._primary_tenant_id(user)
        issued = self._issue_session(user, tenant_id=tenant_id, audit=True, ip=ip, ua=user_agent)
        return issued

    def _verify_password(self, user: User, password: str) -> bool:
        assert user.password_hash is not None
        try:
            self.hasher.verify(user.password_hash, password)
        except VerifyMismatchError:
            return False
        return True

    def _enforce_rate_limit(self, email: str, ip: str | None) -> None:
        window_start = datetime.now(UTC) - timedelta(
            seconds=self.settings.login_rate_limit_window_seconds
        )
        failures = self.session.scalar(
            select(func.count())
            .select_from(LoginAttempt)
            .where(
                LoginAttempt.email == email,
                LoginAttempt.success.is_(False),
                LoginAttempt.attempted_at >= window_start,
            )
        )
        if failures and int(failures) >= self.settings.login_rate_limit_attempts:
            raise AuthRateLimited("too many failed attempts; try again later")

    def _primary_tenant_id(self, user: User) -> uuid.UUID | None:
        return self.session.scalar(
            select(Membership.tenant_id)
            .where(
                Membership.user_id == user.id, Membership.status == MembershipStatus.ACTIVE.value
            )
            .order_by(Membership.joined_at)
            .limit(1)
        )

    def _issue_session(
        self,
        user: User,
        *,
        tenant_id: uuid.UUID | None,
        audit: bool,
        ip: str | None = None,
        ua: str | None = None,
    ) -> SessionIssued:
        refresh_token = secrets.token_urlsafe(_RAND_TOKEN_BYTES)
        session = AuthSession(
            user_id=user.id,
            tenant_id=tenant_id,
            refresh_token_hash=_sha256_hex(refresh_token),
            status=SessionStatus.ACTIVE.value,
            expires_at=datetime.now(UTC) + timedelta(seconds=self.settings.jwt_refresh_ttl),
            last_seen_at=datetime.now(UTC),
            last_ip=ip,
            user_agent=(ua or "")[:512] or None,
        )
        self.session.add(session)
        self.session.flush()
        return self._issue_tokens(
            session, user, tenant_id, refresh_token=refresh_token, audit=audit, ip=ip
        )

    def _issue_tokens(
        self,
        session: AuthSession,
        user: User,
        tenant_id: uuid.UUID | None,
        *,
        refresh_token: str,
        audit: bool,
        ip: str | None = None,
    ) -> SessionIssued:
        assert session.id is not None
        now = datetime.now(UTC)
        claims: dict[str, Any] = {
            "iss": self.settings.jwt_issuer,
            "aud": self.settings.jwt_audience,
            "iat": int(now.timestamp()),
            "exp": now + timedelta(seconds=self.settings.jwt_access_ttl),
            "sub": str(user.id),
            "sid": str(session.id),
            "typ": "access",
        }
        if tenant_id is not None:
            claims["tid"] = str(tenant_id)
        access_token = pyjwt.encode(claims, self.settings.jwt_secret, self.settings.jwt_algorithm)
        if audit and tenant_id is not None:
            self._audit(
                tenant_id=tenant_id,
                event_type="session.started",
                resource_type=_SESSION_AUDIT_RESOURCE,
                resource_id=str(session.id),
                metadata={"userId": str(user.id), "ip": ip},
            )
        return SessionIssued(
            access_token=access_token,
            refresh_token=refresh_token,
            access_expires_in=self.settings.jwt_access_ttl,
            session_id=session.id,
            user_id=user.id,
            tenant_id=tenant_id,
            roles=self.roles_for_tenant(user.id, tenant_id),
        )

    def roles_for_tenant(self, user_id: uuid.UUID, tenant_id: uuid.UUID | None) -> frozenset[Role]:
        """Roles come from the database, never from the token."""

        if tenant_id is None:
            return frozenset()
        rows = self.session.scalars(
            select(Membership.role).where(
                Membership.user_id == user_id,
                Membership.tenant_id == tenant_id,
                Membership.status == MembershipStatus.ACTIVE.value,
            )
        ).all()
        return frozenset(Role(role) for role in rows)

    def refresh(self, refresh_token: str) -> SessionIssued:
        digest = _sha256_hex(refresh_token)
        session = self.session.scalar(
            select(AuthSession).where(AuthSession.refresh_token_hash == digest)
        )
        if (
            session is None
            or session.status != SessionStatus.ACTIVE.value
            or session.expires_at <= datetime.now(UTC)
        ):
            raise InvalidRefreshToken()
        user = self.session.scalar(select(User).where(User.id == session.user_id))
        if (
            user is None
            or user.status != UserStatus.ACTIVE.value
            and user.status != UserStatus.PENDING_VERIFICATION.value
        ):
            raise AccountDisabled("account is disabled")

        tenant_id: uuid.UUID | None = session.tenant_id
        # Rotation: revoke the consumed session, then issue a brand-new one.
        session.status = SessionStatus.REVOKED.value
        session.revoked_at = datetime.now(UTC)
        self.session.flush()
        return self._issue_session(user, tenant_id=tenant_id, audit=True)

    def logout(self, refresh_token: str) -> None:
        digest = _sha256_hex(refresh_token)
        session = self.session.scalar(
            select(AuthSession).where(AuthSession.refresh_token_hash == digest)
        )
        if session is None:
            return  # idempotent
        session.status = SessionStatus.REVOKED.value
        session.revoked_at = datetime.now(UTC)
        if session.tenant_id is not None:
            self._audit(
                tenant_id=session.tenant_id,
                event_type="session.ended",
                resource_type=_SESSION_AUDIT_RESOURCE,
                resource_id=str(session.id),
            )

    # -- token resolution (consumed by E4-T4) ----------------------------------

    def resolve_access_token(self, token: str) -> Principal:
        try:
            claims = pyjwt.decode(
                token,
                self.settings.jwt_secret,
                algorithms=[self.settings.jwt_algorithm],
                audience=self.settings.jwt_audience,
                issuer=self.settings.jwt_issuer,
            )
        except pyjwt.ExpiredSignatureError as exc:
            raise AuthenticationError("access token expired", code="TOKEN_EXPIRED") from exc
        except pyjwt.InvalidTokenError as exc:
            raise AuthenticationError("access token is invalid", code="AUTH_REQUIRED") from exc
        if claims.get("typ") != "access":
            raise AuthenticationError("access token is invalid", code="AUTH_REQUIRED")

        user_id = claims.get("sub")
        sid = claims.get("sid")
        tid = claims.get("tid")
        if not (isinstance(user_id, str) and isinstance(sid, str)):
            raise AuthenticationError("access token is invalid", code="AUTH_REQUIRED")

        session = self.session.get(AuthSession, uuid.UUID(sid))
        if session is None or session.status != SessionStatus.ACTIVE.value:
            raise AuthenticationError("session is no longer active", code="SESSION_REVOKED")
        user = self.session.get(User, uuid.UUID(user_id))
        if user is None or user.status == UserStatus.DISABLED.value:
            raise AuthenticationError("account is disabled", code="ACCOUNT_DISABLED")
        session.last_seen_at = datetime.now(UTC)

        tenant_id = uuid.UUID(tid) if isinstance(tid, str) else None
        return Principal(
            subject=user.email,
            actor_type=ActorType.USER,
            roles=self.roles_for_tenant(user.id, tenant_id),
            tenant_id=tenant_id,
            actor_id=user.id,
            display_name=user.display_name,
            is_development=False,
        )

    def require_bearer_principal(self, authorization: str | None) -> Principal:
        """Mandatory JWT resolution for ``/me`` style endpoints."""

        if not authorization or not authorization.startswith("Bearer "):
            raise AuthenticationError("authentication required", code="AUTH_REQUIRED")
        return self.resolve_access_token(authorization[len("Bearer ") :].strip())

    # -- me / sessions ----------------------------------------------------------

    def get_user(self, principal: Principal) -> User:
        return self._user_of(principal)

    def update_profile(
        self,
        principal: Principal,
        *,
        display_name: str | None = None,
        profile: dict[str, Any] | None = None,
    ) -> User:
        user = self._user_of(principal)
        if display_name is not None:
            user.display_name = display_name
        if profile is not None:
            user.profile = profile
        self.session.flush()
        return user

    def list_sessions(self, principal: Principal) -> list[AuthSession]:
        user = self._user_of(principal)
        return list(
            self.session.scalars(
                select(AuthSession)
                .where(
                    AuthSession.user_id == user.id,
                    AuthSession.status == SessionStatus.ACTIVE.value,
                    AuthSession.expires_at > datetime.now(UTC),
                )
                .order_by(AuthSession.created_at.desc())
            )
        )

    def revoke_session(self, principal: Principal, session_id: uuid.UUID) -> None:
        user = self._user_of(principal)
        session = self.session.get(AuthSession, session_id)
        if session is None or session.user_id != user.id:
            raise AuthServiceError("session not found", details=[{"sessionId": str(session_id)}])
        if session.status == SessionStatus.ACTIVE.value:
            session.status = SessionStatus.REVOKED.value
            session.revoked_at = datetime.now(UTC)
        self.session.flush()

    # -- helpers ----------------------------------------------------------------

    def _user_of(self, principal: Principal) -> User:
        if (
            principal.is_development
            or principal.actor_type is not ActorType.USER
            or principal.actor_id is None
        ):
            raise AuthenticationError(
                "the development principal has no user record; authenticate with a bearer token",
                code="USER_REQUIRED",
            )
        user = self.session.get(User, principal.actor_id)
        if user is None:
            raise AuthenticationError("user record not found", code="AUTH_REQUIRED")
        return user

    def _audit(
        self,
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
                actor_type=ActorType.USER.value,
                event_type=event_type,
                resource_type=resource_type,
                resource_id=resource_id,
                before=before,
                after=after,
                event_metadata=metadata,
            )
        )
