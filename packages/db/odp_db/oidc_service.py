"""OIDC authorization-code login (D9/E4-T10).

Single active provider configured through ``Settings`` (``oidc_issuer`` and
friends). The browser flow:

1. ``GET /api/v1/auth/oidc/authorize`` mints ``state``/``nonce``/PKCE
   ``code_verifier``, packs them into a signed HttpOnly cookie on the API
   origin, and 302s to the IdP.
2. ``GET /api/v1/auth/oidc/callback`` verifies state against the cookie,
   exchanges the code (PKCE + client secret), validates the ``id_token``
   against the issuer's JWKS (RS256, ``iss``/``aud``/``exp``/``nonce``), and
   resolves the identity by ``(issuer, subject)``.
3. Known identity → session issued. First login with a verified email →
   provisioned like ``register`` (user + tenant + main project + owner
   membership), never silently taking over an existing email (``EMAIL_CONFLICT``
   instead; explicit binding goes through ``POST /auth/oidc/bind``).
4. Because the API cannot set web-origin cookies, the callback stores the
   token pair behind a one-time random code and 302s to the web handoff page;
   ``POST /auth/oidc/complete`` trades the code for the ``TokenResponse``.

The token endpoint traffic goes through an injectable ``httpx`` client so
integration tests can stub the issuer (discovery/token/JWKS).
"""

from __future__ import annotations

import base64
import hashlib
import json
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
import jwt as pyjwt
from jwt.algorithms import RSAAlgorithm
from sqlalchemy import delete, select

from odp_core.enums import MembershipStatus, UserStatus
from odp_core.settings import Settings, get_settings
from odp_db.auth_service import (
    AccountDisabled,
    AuthServiceError,
    SessionIssued,
    _sha256_hex,
    _slugify,
)
from odp_db.models import Membership, OidcLoginCode, Project, Tenant, User, UserIdentity

_FLOW_COOKIE_TTL_SECONDS = 600
_LOGIN_CODE_TTL_SECONDS = 60
_RAND_CODE_BYTES = 32


class OidcNotConfigured(AuthServiceError):
    code = "OIDC_NOT_CONFIGURED"
    status_code = 404

    def __init__(self) -> None:
        super().__init__("OIDC login is not configured on this deployment")


class OidcFlowError(AuthServiceError):
    """State/nonce/PKCE flow cookie problems: one stable browser-visible code."""

    code = "OIDC_STATE_MISMATCH"
    status_code = 400

    def __init__(self) -> None:
        super().__init__("OIDC login flow state is invalid or expired; restart the login")


class OidcExchangeError(AuthServiceError):
    code = "OIDC_EXCHANGE_FAILED"
    status_code = 502

    def __init__(self) -> None:
        super().__init__("token exchange with the OIDC provider failed")


class OidcIdentityError(AuthServiceError):
    code = "OIDC_IDENTITY_INVALID"
    status_code = 502

    def __init__(self) -> None:
        super().__init__("OIDC id_token failed validation")


class OidcEmailUnavailable(AuthServiceError):
    code = "OIDC_EMAIL_UNAVAILABLE"
    status_code = 400

    def __init__(self) -> None:
        super().__init__(
            "the OIDC provider did not return a verified email; ask your administrator to bind the account"
        )


class OidcEmailConflict(AuthServiceError):
    """No silent takeover: an OIDC identity claiming an existing email must bind."""

    code = "EMAIL_CONFLICT"
    status_code = 409

    def __init__(self) -> None:
        super().__init__(
            "this email already belongs to an ODP account; sign in and bind the OIDC identity from account settings"
        )


class OidcLoginCodeInvalid(AuthServiceError):
    code = "OIDC_LOGIN_CODE_INVALID"
    status_code = 400

    def __init__(self) -> None:
        super().__init__("login code is invalid, expired, or already used")


@dataclass(frozen=True, slots=True)
class OidcFlow:
    """Values carried through the browser round trip in the signed cookie."""

    state: str
    nonce: str
    code_verifier: str


@dataclass(frozen=True, slots=True)
class RedeemedLogin:
    """Token pair (plus session facts) handed out by the ``complete`` endpoint."""

    access_token: str
    refresh_token: str
    access_expires_in: int
    session_id: uuid.UUID
    user_id: uuid.UUID
    tenant_id: uuid.UUID | None
    roles: list[str]


class OidcService:
    """Session-scoped OIDC login service (single configured issuer)."""

    def __init__(
        self,
        session: Any,
        settings: Settings | None = None,
        http: httpx.Client | None = None,
    ) -> None:
        self.session = session
        self.settings = settings or get_settings()
        self._http = http
        self._discovery: dict[str, Any] | None = None

    # -- configuration ---------------------------------------------------------

    @property
    def configured(self) -> bool:
        return bool(
            self.settings.oidc_issuer
            and self.settings.oidc_client_id
            and self.settings.oidc_client_secret
        )

    @property
    def issuer(self) -> str:
        return self.settings.oidc_issuer.rstrip("/")

    @property
    def redirect_uri(self) -> str:
        return self.settings.oidc_redirect_uri or (
            f"{self.settings.public_api_url.rstrip('/')}/api/v1/auth/oidc/callback"
        )

    def _client(self) -> httpx.Client:
        return self._http or httpx.Client(timeout=self.settings.oidc_http_timeout)

    # -- discovery / JWKS ------------------------------------------------------

    def _discovery_doc(self) -> dict[str, Any]:
        if not self.configured:
            raise OidcNotConfigured()
        if self._discovery is None:
            response = self._client().get(
                f"{self.issuer}/.well-known/openid-configuration",
                timeout=self.settings.oidc_http_timeout,
            )
            if response.status_code != 200:
                raise OidcExchangeError()
            self._discovery = response.json()
        return self._discovery

    def _jwks(self) -> dict[str, Any]:
        jwks_uri = self._discovery_doc().get("jwks_uri")
        if not jwks_uri:
            raise OidcExchangeError()
        response = self._client().get(jwks_uri, timeout=self.settings.oidc_http_timeout)
        if response.status_code != 200:
            raise OidcExchangeError()
        return response.json()

    # -- authorize -------------------------------------------------------------

    def new_flow(self) -> OidcFlow:
        verifier = secrets.token_urlsafe(48)
        return OidcFlow(
            state=secrets.token_urlsafe(24),
            nonce=secrets.token_urlsafe(24),
            code_verifier=verifier,
        )

    def encode_flow_cookie(self, flow: OidcFlow) -> str:
        now = datetime.now(UTC)
        return pyjwt.encode(
            {
                "typ": "oidc-flow",
                "state": flow.state,
                "nonce": flow.nonce,
                "cvv": flow.code_verifier,
                "iat": int(now.timestamp()),
                "exp": int((now + timedelta(seconds=_FLOW_COOKIE_TTL_SECONDS)).timestamp()),
            },
            self.settings.jwt_secret,
            algorithm="HS256",
        )

    def decode_flow_cookie(self, value: str, *, state: str) -> OidcFlow:
        try:
            claims = pyjwt.decode(
                value,
                self.settings.jwt_secret,
                algorithms=["HS256"],
                options={"require": ["exp", "state", "nonce", "cvv"]},
            )
        except pyjwt.PyJWTError as exc:
            raise OidcFlowError() from exc
        if claims.get("typ") != "oidc-flow" or not secrets.compare_digest(
            claims.get("state", ""), state
        ):
            raise OidcFlowError()
        return OidcFlow(state=state, nonce=claims["nonce"], code_verifier=claims["cvv"])

    def authorize_url(self, flow: OidcFlow) -> str:
        document = self._discovery_doc()
        authorization_endpoint = document.get("authorization_endpoint")
        if not authorization_endpoint:
            raise OidcExchangeError()
        digest = hashlib.sha256(flow.code_verifier.encode("ascii")).digest()
        challenge = base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")
        params = {
            "response_type": "code",
            "client_id": self.settings.oidc_client_id,
            "redirect_uri": self.redirect_uri,
            "scope": self.settings.oidc_scopes,
            "state": flow.state,
            "nonce": flow.nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
        }
        return f"{authorization_endpoint}?{urlencode(params)}"

    # -- callback --------------------------------------------------------------

    def exchange_code(self, code: str, flow: OidcFlow) -> dict[str, Any]:
        token_endpoint = self._discovery_doc().get("token_endpoint")
        if not token_endpoint:
            raise OidcExchangeError()
        response = self._client().post(
            token_endpoint,
            data={
                "grant_type": "authorization_code",
                "code": code,
                "redirect_uri": self.redirect_uri,
                "client_id": self.settings.oidc_client_id,
                "client_secret": self.settings.oidc_client_secret,
                "code_verifier": flow.code_verifier,
            },
            headers={"Accept": "application/json"},
            timeout=self.settings.oidc_http_timeout,
        )
        if response.status_code != 200:
            raise OidcExchangeError()
        payload = response.json()
        if not isinstance(payload.get("id_token"), str):
            raise OidcExchangeError()
        return payload

    def verify_id_token(
        self,
        id_token: str,
        *,
        expected_nonce: str | None = None,
    ) -> dict[str, Any]:
        # Fetch discovery/JWKS eagerly so provider errors surface before parsing.
        self._discovery_doc()
        try:
            header = pyjwt.get_unverified_header(id_token)
        except pyjwt.PyJWTError as exc:
            raise OidcIdentityError() from exc
        if header.get("alg") != "RS256":
            raise OidcIdentityError()
        jwks = self._jwks()
        candidates = [key for key in jwks.get("keys", []) if key.get("kid") == header.get("kid")]
        if not candidates:
            raise OidcIdentityError()
        try:
            from typing import cast

            from cryptography.hazmat.primitives.asymmetric.rsa import RSAPublicKey

            public_key = cast(RSAPublicKey, RSAAlgorithm.from_jwk(json.dumps(candidates[0])))
            claims = pyjwt.decode(
                id_token,
                public_key,
                algorithms=["RS256"],
                audience=self.settings.oidc_client_id,
                issuer=self.issuer,
                options={"require": ["exp", "iat", "sub"]},
            )
        except pyjwt.PyJWTError as exc:
            raise OidcIdentityError() from exc
        if expected_nonce is not None and not secrets.compare_digest(
            claims.get("nonce", ""), expected_nonce
        ):
            raise OidcIdentityError()
        return claims

    def login_from_claims(
        self,
        claims: dict[str, Any],
        *,
        ip: str | None = None,
        ua: str | None = None,
    ) -> SessionIssued:
        """Resolve ``(issuer, subject)``; provision on first verified-email login."""

        subject = str(claims.get("sub", ""))
        if not subject:
            raise OidcIdentityError()
        identity = self.session.scalar(
            select(UserIdentity).where(
                UserIdentity.issuer == self.issuer, UserIdentity.subject == subject
            )
        )
        if identity is not None:
            user = self.session.get(User, identity.user_id)
            if user is None:
                raise OidcIdentityError()
            if user.status == UserStatus.DISABLED.value:
                raise AccountDisabled("account is disabled")
            return self._issue_session(user, ip=ip, ua=ua)

        # First sight of this identity: only a verified email may provision.
        email = claims.get("email")
        email_verified = claims.get("email_verified") is True
        if not isinstance(email, str) or not email_verified:
            raise OidcEmailUnavailable()
        normalized = self._normalize_email(email)

        existing = self.session.scalar(select(User).where(User.email == normalized))
        if existing is not None:
            if existing.status == UserStatus.DISABLED.value:
                raise AccountDisabled("account is disabled")
            raise OidcEmailConflict()

        user, tenant_id = self._provision(normalized, claims)
        self.session.add(
            UserIdentity(
                user_id=user.id,
                issuer=self.issuer,
                subject=subject,
                bound_email=normalized,
            )
        )
        self.session.flush()
        return self._issue_session(user, ip=ip, ua=ua)

    def bind_identity(
        self,
        user: User,
        id_token: str,
        *,
        tenant_id: uuid.UUID | None = None,
    ) -> None:
        """Explicit binding from account settings: email must match exactly."""

        claims = self.verify_id_token(id_token)
        subject = str(claims.get("sub", ""))
        if not subject:
            raise OidcIdentityError()
        email = claims.get("email")
        if not isinstance(email, str):
            raise OidcEmailUnavailable()
        normalized = self._normalize_email(email)
        if normalized != user.email:
            raise OidcEmailConflict()

        identity = self.session.scalar(
            select(UserIdentity).where(
                UserIdentity.issuer == self.issuer, UserIdentity.subject == subject
            )
        )
        if identity is not None:
            if identity.user_id == user.id:
                return  # already bound: idempotent success
            raise OidcEmailConflict()
        self.session.add(
            UserIdentity(
                user_id=user.id, issuer=self.issuer, subject=subject, bound_email=normalized
            )
        )
        self.session.flush()
        if tenant_id is not None:
            self._audit(
                tenant_id,
                event_type="user.oidc_bound",
                resource_type="user",
                resource_id=str(user.id),
                metadata={"issuer": self.issuer},
            )

    # -- one-time login code (backend callback → web handoff) -------------------

    def issue_login_code(
        self,
        *,
        access_token: str,
        refresh_token: str,
        access_expires_in: int,
    ) -> str:
        now = datetime.now(UTC)
        self.session.execute(delete(OidcLoginCode).where(OidcLoginCode.expires_at < now))
        raw = secrets.token_urlsafe(_RAND_CODE_BYTES)
        self.session.add(
            OidcLoginCode(
                code_hash=_sha256_hex(raw),
                access_token=access_token,
                refresh_token=refresh_token,
                access_expires_in=access_expires_in,
                expires_at=now + timedelta(seconds=_LOGIN_CODE_TTL_SECONDS),
            )
        )
        self.session.flush()
        return raw

    def redeem_login_code(self, code: str) -> RedeemedLogin:
        row = self.session.get(OidcLoginCode, _sha256_hex(code))
        if row is None or row.used_at is not None:
            raise OidcLoginCodeInvalid()
        now = datetime.now(UTC)
        if row.expires_at < now:
            raise OidcLoginCodeInvalid()
        row.used_at = now
        self.session.flush()
        try:
            claims = pyjwt.decode(
                row.access_token,
                self.settings.jwt_secret,
                algorithms=[self.settings.jwt_algorithm],
                issuer=self.settings.jwt_issuer,
                audience=self.settings.jwt_audience,
                options={"require": ["exp", "sid", "sub"]},
            )
        except pyjwt.PyJWTError as exc:
            raise OidcLoginCodeInvalid() from exc
        from odp_db.auth_service import AuthService

        auth = AuthService(self.session, settings=self.settings)
        user_id = uuid.UUID(str(claims["sub"]))
        tenant_id = uuid.UUID(str(claims["tid"])) if claims.get("tid") else None
        roles = sorted(role.value for role in auth.roles_for_tenant(user_id, tenant_id))
        return RedeemedLogin(
            access_token=row.access_token,
            refresh_token=row.refresh_token,
            access_expires_in=row.access_expires_in,
            session_id=uuid.UUID(str(claims["sid"])),
            user_id=user_id,
            tenant_id=tenant_id,
            roles=roles,
        )

    # -- helpers ---------------------------------------------------------------

    def _normalize_email(self, email: str) -> str:
        from email_validator import EmailNotValidError, validate_email

        try:
            validated = validate_email(email.strip().lower(), check_deliverability=False)
        except EmailNotValidError as exc:
            raise OidcEmailUnavailable() from exc
        return validated.normalized

    def _provision(self, email: str, claims: dict[str, Any]) -> tuple[User, uuid.UUID]:
        """Register-equivalent provisioning: user + tenant + main project + owner."""

        local = email.split("@", 1)[0]
        tenant_name = claims.get("name") or local
        slug = _slugify(local) or "tenant"
        slug = self._unique_tenant_slug(slug)
        tenant = Tenant(slug=slug, name=str(tenant_name))
        project = Project(tenant=tenant, slug="main", name="Main project")
        user = User(
            email=email,
            display_name=claims.get("name") or local,
            status=UserStatus.ACTIVE.value,
            email_verified_at=datetime.now(UTC),
        )
        from odp_core.enums import Role

        membership = Membership(
            tenant=tenant,
            user=user,
            role=Role.OWNER.value,
            status=MembershipStatus.ACTIVE.value,
        )
        self.session.add_all([tenant, project, user, membership])
        self.session.flush()
        self._audit(
            tenant.id,
            event_type="user.registered",
            resource_type="user",
            resource_id=str(user.id),
            after={"email": user.email, "tenantId": str(tenant.id), "source": "oidc"},
        )
        self._audit(
            tenant.id,
            event_type="tenant.created",
            resource_type="tenant",
            resource_id=str(tenant.id),
            after={"slug": tenant.slug, "source": "oidc"},
        )
        return user, tenant.id

    def _unique_tenant_slug(self, slug: str) -> str:
        candidate = slug
        suffix = 2
        while self.session.scalar(select(Tenant.id).where(Tenant.slug == candidate)) is not None:
            candidate = f"{slug}-{suffix}"
            suffix += 1
        return candidate

    def _issue_session(
        self,
        user: User,
        *,
        ip: str | None = None,
        ua: str | None = None,
    ) -> SessionIssued:
        tenant_id = self.session.scalar(
            select(Membership.tenant_id)
            .where(
                Membership.user_id == user.id,
                Membership.status == MembershipStatus.ACTIVE.value,
            )
            .order_by(Membership.created_at)
            .limit(1)
        )
        from odp_db.auth_service import AuthService

        issuer = AuthService(self.session, settings=self.settings)
        return issuer._issue_session(user, tenant_id=tenant_id, audit=True, ip=ip, ua=ua)

    def _audit(
        self,
        tenant_id: uuid.UUID,
        *,
        event_type: str,
        resource_type: str,
        resource_id: str,
        before: dict[str, Any] | None = None,
        after: dict[str, Any] | None = None,
        metadata: dict[str, Any] | None = None,
    ) -> None:
        from odp_core.enums import ActorType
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
