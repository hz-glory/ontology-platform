"""Password authentication: registration, login, sessions, and token rotation.

Scope (D9/E4-T2): password ``register``/``login``, opaque refresh tokens with
rotation, logout, session listing/revocation, and JWT access-token issuance.
The API `` dépendence`` boundary switch (``AUTH_MODE=jwt``) and the tenant/member
management APIs arrive in E4-T4/T5; this service already returns the principal
resolution those tasks will wire in.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
import secrets
import struct
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

import jwt as pyjwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.fernet import Fernet
from cryptography.fernet import InvalidToken as FernetInvalidToken
from email_validator import EmailNotValidError, validate_email
from sqlalchemy import delete, func, select, update

from odp_core.auth import AuthenticationError, Principal
from odp_core.enums import (
    ActorType,
    AuthTokenType,
    InvitationStatus,
    MembershipStatus,
    Role,
    SessionStatus,
    UserStatus,
)
from odp_core.ids import uuid7
from odp_core.settings import Settings, get_settings
from odp_db.email_service import EmailSender
from odp_db.models import (
    AuthSession,
    AuthToken,
    Group,
    GroupMember,
    Invitation,
    LoginAttempt,
    Membership,
    Project,
    SupportGrant,
    Tenant,
    User,
    UserIdentity,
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


class InvalidToken(AuthServiceError):
    """Verify/reset/invite tokens: one code covers invalid, expired, used."""

    code = "TOKEN_INVALID"
    status_code = 400

    def __init__(self) -> None:
        super().__init__("token is invalid, expired, or already used")


class MfaError(AuthServiceError):
    """TOTP enrollment/verification failures (P0-7)."""

    code = "MFA_INVALID_CODE"
    status_code = 400

    def __init__(self, message: str = "invalid TOTP code or recovery code") -> None:
        super().__init__(message)


class MfaNotEnabled(MfaError):
    code = "MFA_NOT_ENABLED"


class MfaAlreadyEnabled(MfaError):
    code = "MFA_ALREADY_ENABLED"
    status_code = 409


class InvalidCurrentPassword(AuthServiceError):
    code = "INVALID_CURRENT_PASSWORD"
    status_code = 400


@dataclass(frozen=True, slots=True)
class MfaChallenge:
    """Password verified, but a second factor must be supplied before a session."""

    challenge_token: str
    user_id: uuid.UUID
    email: str


@dataclass(frozen=True, slots=True)
class AcceptInvitationResult:
    """Outcome of ``accept_invitation``; a session is issued to new users only."""

    user_id: uuid.UUID
    tenant_id: uuid.UUID
    tenant_slug: str
    created_user: bool
    session: SessionIssued | None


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


def _totp_code(secret: str, counter: int) -> str:
    """RFC 6238 TOTP/SHA-1, 6 digits, 30-second step (no runtime dependency)."""

    padded = secret + "=" * (-len(secret) % 8)
    key = base64.b32decode(padded, casefold=True)
    digest = hmac.new(key, struct.pack(">Q", counter), hashlib.sha1).digest()
    offset = digest[-1] & 0x0F
    binary = struct.unpack(">I", digest[offset : offset + 4])[0] & 0x7FFFFFFF
    return f"{binary % 1_000_000:06d}"


def _totp_valid(secret: str, code: str) -> bool:
    if not re.fullmatch(r"\d{6}", code):
        return False
    counter = int(datetime.now(UTC).timestamp()) // 30
    return any(
        hmac.compare_digest(_totp_code(secret, counter + delta), code) for delta in (-1, 0, 1)
    )


class AuthService:
    """Session-scoped password authentication service."""

    hasher: PasswordHasher = PasswordHasher()

    def __init__(self, session: Any, settings: Settings | None = None) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self.sender = EmailSender(self.settings)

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
        self.send_verification_email(user)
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
    ) -> SessionIssued | MfaChallenge:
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

        if user.mfa_enabled:
            challenge = self._issue_auth_token(user.id, AuthTokenType.MFA_CHALLENGE)
            return MfaChallenge(challenge_token=challenge, user_id=user.id, email=normalized)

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

    def groups_for_member(self, user_id: uuid.UUID, tenant_id: uuid.UUID | None) -> frozenset[str]:
        """Group names follow the tenant membership like roles do."""

        if tenant_id is None:
            return frozenset()
        rows = self.session.scalars(
            select(Group.name)
            .join(GroupMember, GroupMember.group_id == Group.id)
            .where(GroupMember.user_id == user_id, Group.tenant_id == tenant_id)
        ).all()
        return frozenset(rows)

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

    def _support_grant_context(
        self, user: User, tenant_id: uuid.UUID | None
    ) -> tuple[uuid.UUID, frozenset[str], datetime] | None:
        """Active FDE support grant for this user+tenant, if any (PRD §5.14).

        Grants found expired here are transitioned lazily so API access stops
        immediately even between worker sweeps.
        """

        from odp_db.support_grant_service import expire_due_support_grants

        if tenant_id is None:
            return None
        now = datetime.now(UTC)
        stale = self.session.scalars(
            select(SupportGrant).where(
                SupportGrant.tenant_id == tenant_id,
                SupportGrant.user_id == user.id,
                SupportGrant.status == "active",
                SupportGrant.expires_at <= now,
            )
        ).all()
        if stale:
            expire_due_support_grants(self.session)
        grant = self.session.scalar(
            select(SupportGrant).where(
                SupportGrant.tenant_id == tenant_id,
                SupportGrant.user_id == user.id,
                SupportGrant.status == "active",
                SupportGrant.expires_at > now,
            )
        )
        if grant is None:
            return None
        return grant.id, frozenset(grant.scopes or []), grant.expires_at

    # -- SSO session issuance ----------------------------------------------

    def issue_sso_session(
        self,
        user: User,
        tenant_id: uuid.UUID,
        *,
        ip: str | None = None,
    ) -> SessionIssued:
        """Issue a normal session pair after an external IdP assertion."""

        refresh_token = secrets.token_urlsafe(32)
        session = AuthSession(
            id=uuid7(),
            user_id=user.id,
            tenant_id=tenant_id,
            refresh_token_hash=_sha256_hex(refresh_token),
            expires_at=datetime.now(UTC) + timedelta(seconds=self.settings.jwt_refresh_ttl),
            last_ip=ip,
        )
        self.session.add(session)
        self.session.flush()
        return self._issue_tokens(
            session,
            user,
            tenant_id,
            refresh_token=refresh_token,
            audit=True,
            ip=ip,
        )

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
            error = AuthenticationError("account is disabled", code="ACCOUNT_DISABLED")
            error.status_code = 403  # authenticated identity, forbidden account
            raise error
        session.last_seen_at = datetime.now(UTC)

        tenant_id = uuid.UUID(tid) if isinstance(tid, str) else None
        # Resolve the grant context first: grants found expired here are
        # transitioned lazily, so role computation below already sees the
        # deactivated grant membership ("API/UI immediately reject", §5.14).
        grant_context = self._support_grant_context(user, tenant_id)
        roles = self.roles_for_tenant(user.id, tenant_id)
        actor_type = ActorType.USER
        grant_id: uuid.UUID | None = None
        grant_scopes: frozenset[str] = frozenset()
        grant_expires_at: datetime | None = None
        if grant_context is not None and roles == frozenset({Role.VIEWER}):
            # Access rests on a support grant: act as fde_support so audit
            # rows carry the actor type and every service can scope-gate.
            grant_id, grant_scopes, grant_expires_at = grant_context
            actor_type = ActorType.FDE_SUPPORT
        return Principal(
            subject=user.email,
            actor_type=actor_type,
            roles=roles,
            tenant_id=tenant_id,
            actor_id=user.id,
            display_name=user.display_name,
            is_development=False,
            groups=self.groups_for_member(user.id, tenant_id),
            grant_id=grant_id,
            grant_scopes=grant_scopes,
            grant_expires_at=grant_expires_at,
        )

    def require_bearer_principal(self, authorization: str | None) -> Principal:
        """Mandatory JWT resolution for ``/me`` style endpoints."""

        if not authorization or not authorization.startswith("Bearer "):
            raise AuthenticationError("authentication required", code="AUTH_REQUIRED")
        return self.resolve_access_token(authorization[len("Bearer ") :].strip())

    # -- email verification / password reset / invitations ---------------------

    def send_verification_email(self, user: User) -> str:
        """Issue a single-use email-verification token and send the mail."""

        raw = self._issue_auth_token(user.id, AuthTokenType.EMAIL_VERIFICATION)
        self.sender.send(
            to=user.email,
            subject="Verify your ODP account",
            body=(
                f"Welcome to ODP!\n\n"
                f"Verify your email address:\n"
                f"{self.settings.public_web_url}/verify-email?token={raw}\n\n"
                f"Token: {raw}\n\n"
                f"This link expires in {self.settings.email_verification_ttl // 3600} hours."
            ),
        )
        return raw

    def resend_verification(self, email: str) -> None:
        """Resend the verification mail; silently ignores unknown addresses."""

        user = self.session.scalar(select(User).where(User.email == self._normalize_email(email)))
        if user is None or user.email_verified_at is not None:
            return  # no enumeration: same 204 for every caller
        self.send_verification_email(user)

    def verify_email(self, token: str) -> User:
        row = self._consume_auth_token(token, AuthTokenType.EMAIL_VERIFICATION)
        user = self.session.get(User, row.user_id)
        if user is None:
            raise InvalidToken()
        if user.email_verified_at is None:
            user.email_verified_at = datetime.now(UTC)
        if user.status == UserStatus.PENDING_VERIFICATION.value:
            user.status = UserStatus.ACTIVE.value
        self.session.flush()
        return user

    def request_password_reset(self, email: str) -> str | None:
        """Issue a reset token when the account exists; always non-enumerating.

        Returns the raw token (for tests and later queue-based delivery); the
        HTTP layer ignores it and answers a uniform 204.
        """

        user = self.session.scalar(select(User).where(User.email == self._normalize_email(email)))
        if user is None or user.password_hash is None:
            return None
        raw = self._issue_auth_token(user.id, AuthTokenType.PASSWORD_RESET)
        self.sender.send(
            to=user.email,
            subject="Reset your ODP password",
            body=(
                f"A password reset was requested for your account.\n\n"
                f"Set a new password:\n"
                f"{self.settings.public_web_url}/reset-password?token={raw}\n\n"
                f"Token: {raw}\n\n"
                f"This link expires in {self.settings.password_reset_ttl // 60} minutes."
            ),
        )
        return raw

    def reset_password(self, token: str, new_password: str) -> User:
        self._validate_password(new_password)
        row = self._consume_auth_token(token, AuthTokenType.PASSWORD_RESET)
        user = self.session.get(User, row.user_id)
        if user is None:
            raise InvalidToken()
        user.password_hash = self.hasher.hash(new_password)
        # Any stolen refresh credential dies with the password change.
        self.session.execute(
            update(AuthSession)
            .where(
                AuthSession.user_id == user.id,
                AuthSession.status == SessionStatus.ACTIVE.value,
            )
            .values(status=SessionStatus.REVOKED.value, revoked_at=datetime.now(UTC))
        )
        self.session.flush()
        return user

    # -- identity baseline: password, TOTP MFA, OIDC bindings (P0-7) -----------

    def change_password(
        self, principal: Principal, current_password: str, new_password: str
    ) -> None:
        """Change a user's own password after verifying the current one."""

        user = self._user_of(principal)
        if user.password_hash is None or not self._verify_password(user, current_password):
            raise InvalidCurrentPassword("current password is incorrect")
        self._validate_password(new_password)
        user.password_hash = self.hasher.hash(new_password)
        self._audit_identity(user, "user.password_changed", {"selfService": True})

    def mfa_status(self, principal: Principal) -> dict[str, Any]:
        user = self._user_of(principal)
        return {
            "enabled": bool(user.mfa_enabled),
            "recoveryCodesRemaining": len(user.mfa_recovery_codes or []),
        }

    def mfa_setup(self, principal: Principal) -> dict[str, str]:
        """Generate a pending secret; MFA is not active until ``mfa_enable``."""

        user = self._user_of(principal)
        if user.mfa_enabled:
            raise MfaAlreadyEnabled("MFA is already enabled")
        secret = base64.b32encode(secrets.token_bytes(20)).decode("ascii").rstrip("=")
        user.mfa_secret = self._encrypt_secret(secret)
        self.session.flush()
        label = quote(user.email, safe="")
        return {
            "secret": secret,
            "otpauthUri": (
                f"otpauth://totp/ODP:{label}?secret={secret}"
                "&issuer=ODP&algorithm=SHA1&digits=6&period=30"
            ),
        }

    def mfa_enable(self, principal: Principal, code: str) -> list[str]:
        user = self._user_of(principal)
        secret = self._decrypt_secret(user)
        if not _totp_valid(secret, code):
            raise MfaError()
        if user.mfa_enabled:
            raise MfaAlreadyEnabled("MFA is already enabled")
        codes = self._new_recovery_codes()
        user.mfa_recovery_codes = [self._recovery_hash(code) for code in codes]
        user.mfa_enabled = True
        self._audit_identity(user, "user.mfa_enabled", {"recoveryCodes": len(codes)})
        return codes

    def mfa_disable(self, principal: Principal, code: str) -> None:
        user = self._user_of(principal)
        self._verify_second_factor(user, code)
        user.mfa_enabled = False
        user.mfa_secret = None
        user.mfa_recovery_codes = []
        self._audit_identity(user, "user.mfa_disabled", {})

    def regenerate_recovery_codes(self, principal: Principal, code: str) -> list[str]:
        user = self._user_of(principal)
        self._verify_second_factor(user, code)
        codes = self._new_recovery_codes()
        user.mfa_recovery_codes = [self._recovery_hash(item) for item in codes]
        self._audit_identity(user, "user.mfa_recovery_codes_regenerated", {})
        return codes

    def verify_mfa(
        self,
        challenge_token: str,
        *,
        code: str | None = None,
        recovery_code: str | None = None,
        ip: str | None = None,
        user_agent: str | None = None,
    ) -> SessionIssued:
        """Exchange a verified password challenge for a session."""

        row = self.session.scalar(
            select(AuthToken).where(
                AuthToken.token_hash == _sha256_hex(challenge_token),
                AuthToken.type == AuthTokenType.MFA_CHALLENGE.value,
            )
        )
        if row is None or row.consumed_at is not None or row.expires_at <= datetime.now(UTC):
            raise InvalidToken()
        user = self.session.get(User, row.user_id)
        if user is None or not user.mfa_enabled:
            raise InvalidToken()
        if recovery_code:
            hashed = self._recovery_hash(recovery_code.strip().upper())
            codes = list(user.mfa_recovery_codes or [])
            if hashed not in codes:
                raise MfaError()
            codes.remove(hashed)
            user.mfa_recovery_codes = codes
        elif code:
            if not _totp_valid(self._decrypt_secret(user), code):
                raise MfaError()
        else:
            raise MfaError()
        row.consumed_at = datetime.now(UTC)
        self.session.flush()
        return self._issue_session(
            user,
            tenant_id=self._primary_tenant_id(user),
            audit=True,
            ip=ip,
            ua=user_agent,
        )

    def oidc_identities(self, principal: Principal) -> list[UserIdentity]:
        """Bound external identities shown in account settings."""

        user = self._user_of(principal)
        return list(
            self.session.scalars(
                select(UserIdentity)
                .where(UserIdentity.user_id == user.id)
                .order_by(UserIdentity.created_at)
            )
        )

    # -- MFA internals ---------------------------------------------------------

    def _fernet(self) -> Fernet:
        key = base64.urlsafe_b64encode(
            hashlib.sha256(f"{self.settings.jwt_secret}:totp-mfa".encode()).digest()
        )
        return Fernet(key)

    def _encrypt_secret(self, secret: str) -> str:
        return self._fernet().encrypt(secret.encode("ascii")).decode("ascii")

    def _decrypt_secret(self, user: User) -> str:
        if not user.mfa_secret:
            raise MfaNotEnabled("MFA is not enrolled")
        try:
            return self._fernet().decrypt(user.mfa_secret.encode("ascii")).decode("ascii")
        except FernetInvalidToken as exc:
            raise MfaNotEnabled("MFA secret cannot be decrypted") from exc

    @staticmethod
    def _recovery_hash(code: str) -> str:
        return _sha256_hex(code.strip().upper())

    @staticmethod
    def _new_recovery_codes() -> list[str]:
        alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
        return [
            "-".join("".join(secrets.choice(alphabet) for _ in range(5)) for _ in range(2))
            for _ in range(10)
        ]

    def _verify_second_factor(self, user: User, code: str) -> None:
        if not user.mfa_enabled:
            raise MfaNotEnabled("MFA is not enabled")
        stripped = code.strip().upper()
        if "-" in stripped:
            hashed = self._recovery_hash(stripped)
            codes = list(user.mfa_recovery_codes or [])
            if hashed not in codes:
                raise MfaError()
            codes.remove(hashed)
            user.mfa_recovery_codes = codes
            return
        if not _totp_valid(self._decrypt_secret(user), stripped):
            raise MfaError()

    def _audit_identity(self, user: User, event_type: str, metadata: dict[str, Any]) -> None:
        tenant_id = self._primary_tenant_id(user)
        if tenant_id is None:
            return
        self._audit(
            tenant_id=tenant_id,
            event_type=event_type,
            resource_type="user",
            resource_id=str(user.id),
            metadata=metadata,
        )

    def create_invitation(
        self,
        *,
        tenant_id: uuid.UUID,
        email: str,
        role: Role,
        invited_by: uuid.UUID | None = None,
        tenant_name: str | None = None,
    ) -> str:
        """Invite a new tenant member; resending revokes the previous token."""

        normalized = self._normalize_email(email)
        # Resending: previous pending invitations for the same seat are revoked.
        self.session.execute(
            update(Invitation)
            .where(
                Invitation.tenant_id == tenant_id,
                Invitation.email == normalized,
                Invitation.status == InvitationStatus.PENDING.value,
            )
            .values(status=InvitationStatus.REVOKED.value)
        )
        raw = secrets.token_urlsafe(_RAND_TOKEN_BYTES)
        invitation = Invitation(
            tenant_id=tenant_id,
            email=normalized,
            role=role.value,
            token_hash=_sha256_hex(raw),
            status=InvitationStatus.PENDING.value,
            invited_by=invited_by,
            expires_at=datetime.now(UTC) + timedelta(seconds=self.settings.invitation_ttl),
        )
        self.session.add(invitation)
        self.session.flush()

        tenant = self.session.get(Tenant, tenant_id)
        self.sender.send(
            to=normalized,
            subject=f"You are invited to {tenant.name if tenant else tenant_name or 'ODP'}",
            body=(
                f"You have been invited as {role.value}.\n\n"
                f"Accept the invitation:\n"
                f"{self.settings.public_web_url}/accept-invite?token={raw}\n\n"
                f"Token: {raw}\n\n"
                f"This link expires in {self.settings.invitation_ttl // 86400} days."
            ),
        )
        self._audit(
            tenant_id=tenant_id,
            event_type="member.invited",
            resource_type="invitation",
            resource_id=str(invitation.id),
            after={"email": normalized, "role": role.value},
        )
        return raw

    def accept_invitation(
        self,
        token: str,
        *,
        password: str | None = None,
        display_name: str | None = None,
    ) -> AcceptInvitationResult:
        invitation = self.session.scalar(
            select(Invitation).where(Invitation.token_hash == _sha256_hex(token))
        )
        if (
            invitation is None
            or invitation.status != InvitationStatus.PENDING.value
            or invitation.expires_at <= datetime.now(UTC)
        ):
            raise InvalidToken()

        user = self.session.scalar(select(User).where(User.email == invitation.email))
        created_user = user is None
        if user is None:
            if not password:
                raise AuthServiceError(
                    "password is required to create the invited account",
                    details=[{"field": "password"}],
                )
            self._validate_password(password)
            user = User(
                email=invitation.email,
                display_name=display_name or invitation.email.split("@")[0],
                status=UserStatus.PENDING_VERIFICATION.value,
            )
            user.password_hash = self.hasher.hash(password)
            self.session.add(user)
            self.session.flush()
        elif display_name:
            user.display_name = display_name
        # Accepting proves mailbox ownership of the invitation token.
        if user.email_verified_at is None:
            user.email_verified_at = datetime.now(UTC)
        if user.status == UserStatus.PENDING_VERIFICATION.value:
            user.status = UserStatus.ACTIVE.value

        membership = self.session.scalar(
            select(Membership).where(
                Membership.tenant_id == invitation.tenant_id,
                Membership.user_id == user.id,
            )
        )
        if membership is None:
            membership = Membership(
                tenant_id=invitation.tenant_id,
                user_id=user.id,
                role=invitation.role,
                status=MembershipStatus.ACTIVE.value,
                joined_at=datetime.now(UTC),
            )
            self.session.add(membership)
        elif membership.status != MembershipStatus.ACTIVE.value:
            membership.status = MembershipStatus.ACTIVE.value
            membership.role = invitation.role
        # Bind open FDE support grants for this email so the accepted
        # membership is tied to the grant (§9.58).
        self.session.execute(
            update(SupportGrant)
            .where(
                SupportGrant.tenant_id == invitation.tenant_id,
                SupportGrant.email == invitation.email,
                SupportGrant.user_id.is_(None),
                SupportGrant.status == "active",
            )
            .values(user_id=user.id)
        )
        grant_id = self.session.scalar(
            select(SupportGrant.id).where(
                SupportGrant.tenant_id == invitation.tenant_id,
                SupportGrant.email == invitation.email,
                SupportGrant.user_id == user.id,
                SupportGrant.status == "active",
            )
        )
        if grant_id is not None and membership.grant_id is None:
            membership.grant_id = grant_id
        self.session.flush()

        invitation.status = InvitationStatus.ACCEPTED.value
        invitation.accepted_at = datetime.now(UTC)
        self.session.flush()

        tenant = self.session.get(Tenant, invitation.tenant_id)
        assert tenant is not None
        self._audit(
            tenant_id=tenant.id,
            event_type="member.accepted",
            resource_type="membership",
            resource_id=str(membership.id),
            after={"userId": str(user.id), "role": membership.role},
        )
        session_issued: SessionIssued | None = None
        if created_user:
            session_issued = self._issue_session(user, tenant_id=tenant.id, audit=True)
        return AcceptInvitationResult(
            user_id=user.id,
            tenant_id=tenant.id,
            tenant_slug=tenant.slug,
            created_user=created_user,
            session=session_issued,
        )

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

    def _issue_auth_token(self, user_id: uuid.UUID, type_: AuthTokenType) -> str:
        """Issue a single-use token; unsent/unused tokens of the type are dropped."""

        self.session.execute(
            delete(AuthToken).where(
                AuthToken.user_id == user_id,
                AuthToken.type == type_.value,
                AuthToken.consumed_at.is_(None),
            )
        )
        raw = secrets.token_urlsafe(_RAND_TOKEN_BYTES)
        ttl = {
            AuthTokenType.EMAIL_VERIFICATION: self.settings.email_verification_ttl,
            AuthTokenType.PASSWORD_RESET: self.settings.password_reset_ttl,
            AuthTokenType.INVITATION: self.settings.invitation_ttl,
            AuthTokenType.MFA_CHALLENGE: min(self.settings.password_reset_ttl, 300),
        }[type_]
        self.session.add(
            AuthToken(
                user_id=user_id,
                token_hash=_sha256_hex(raw),
                type=type_.value,
                expires_at=datetime.now(UTC) + timedelta(seconds=ttl),
            )
        )
        self.session.flush()
        return raw

    def _consume_auth_token(self, token: str, type_: AuthTokenType) -> AuthToken:
        """Single use: consumed/reused/expired/foreign tokens are one error code."""

        row = self.session.scalar(
            select(AuthToken).where(
                AuthToken.token_hash == _sha256_hex(token),
                AuthToken.type == type_.value,
            )
        )
        if row is None or row.consumed_at is not None or row.expires_at <= datetime.now(UTC):
            raise InvalidToken()
        row.consumed_at = datetime.now(UTC)
        self.session.flush()
        return row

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
