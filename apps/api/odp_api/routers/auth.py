"""Password authentication endpoints (D9/E4-T2).

Registration, login, refresh-token rotation, logout, and the ``/me`` session
endpoints. These routes never accept the development principal: ``/me`` style
endpoints resolve the caller only from a bearer access token.
``AuthServiceError``/``AuthenticationError`` are converted centrally in
``odp_api.errors``.
"""

from __future__ import annotations

import uuid
from datetime import UTC
from typing import Annotated, Any
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response
from fastapi.responses import RedirectResponse

from odp_api.auth_schemas import (
    AcceptInviteRequest,
    AcceptInviteResponse,
    ChangePasswordRequest,
    EmailOnlyRequest,
    LoginRequest,
    LogoutRequest,
    MeResponse,
    MfaCodeRequest,
    MfaRecoveryCodesResponse,
    MfaRequiredResponse,
    MfaSetupResponse,
    MfaStatusResponse,
    MfaVerifyRequest,
    OidcBindRequest,
    OidcCompleteRequest,
    OidcIdentityResponse,
    OidcStatusResponse,
    RefreshRequest,
    RegisterRequest,
    ResetPasswordRequest,
    SessionResponse,
    TokenResponse,
    UpdateMeRequest,
    VerifyEmailRequest,
)
from odp_api.dependencies import get_auth_service, get_oidc_service, get_runtime_settings
from odp_api.errors import ERROR_RESPONSES
from odp_core.auth import Principal
from odp_core.settings import Settings
from odp_db.auth_service import AuthService, AuthServiceError, MfaChallenge, SessionIssued
from odp_db.models import AuthSession, User
from odp_db.oidc_service import OidcService

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

PrincipalDep = Annotated[Principal, Depends()]

#: Signed flow cookie (state/nonce/PKCE verifier) set on the API origin.
OIDC_FLOW_COOKIE = "odp_oidc_flow"
_OIDC_FLOW_COOKIE_PATH = "/api/v1/auth/oidc"


@router.post(
    "/register",
    response_model=TokenResponse,
    status_code=201,
    responses=ERROR_RESPONSES,
)
def register(
    payload: RegisterRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> TokenResponse:
    issued = service.register(
        email=payload.email,
        password=payload.password,
        tenant_name=payload.tenant_name,
        tenant_slug=payload.tenant_slug,
        display_name=payload.display_name,
    )
    service.session.commit()
    return _token_response(issued)


@router.post(
    "/login",
    response_model=TokenResponse | MfaRequiredResponse,
    responses=ERROR_RESPONSES,
)
def login(
    payload: LoginRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
    x_forwarded_for: Annotated[str, Header()] = "",
    user_agent: Annotated[str, Header()] = "",
) -> TokenResponse | MfaRequiredResponse:
    issued = service.login(
        email=payload.email,
        password=payload.password,
        ip=x_forwarded_for or None,
        user_agent=user_agent or None,
    )
    service.session.commit()
    if isinstance(issued, MfaChallenge):
        return MfaRequiredResponse(challenge_token=issued.challenge_token, email=issued.email)
    return _token_response(issued)


@router.post("/refresh", response_model=TokenResponse, responses=ERROR_RESPONSES)
def refresh(
    payload: RefreshRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> TokenResponse:
    issued = service.refresh(payload.refresh_token)
    service.session.commit()
    return _token_response(issued)


@router.post("/logout", status_code=204, responses=ERROR_RESPONSES)
def logout(
    payload: LogoutRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    service.logout(payload.refresh_token)
    service.session.commit()
    return Response(status_code=204)


@router.post("/change-password", status_code=204, responses=ERROR_RESPONSES)
def change_password(
    payload: ChangePasswordRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    principal = service.require_bearer_principal(authorization)
    service.change_password(principal, payload.current_password, payload.new_password)
    service.session.commit()
    return Response(status_code=204)


@router.get("/mfa/status", response_model=MfaStatusResponse, responses=ERROR_RESPONSES)
def mfa_status(
    service: Annotated[AuthService, Depends(get_auth_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> MfaStatusResponse:
    principal = service.require_bearer_principal(authorization)
    status = service.mfa_status(principal)
    return MfaStatusResponse(
        enabled=bool(status["enabled"]),
        recovery_codes_remaining=int(status["recoveryCodesRemaining"]),
    )


@router.post("/mfa/setup", response_model=MfaSetupResponse, responses=ERROR_RESPONSES)
def mfa_setup(
    service: Annotated[AuthService, Depends(get_auth_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> MfaSetupResponse:
    principal = service.require_bearer_principal(authorization)
    result = service.mfa_setup(principal)
    service.session.commit()
    return MfaSetupResponse(secret=result["secret"], otpauth_uri=result["otpauthUri"])


@router.post(
    "/mfa/enable",
    response_model=MfaRecoveryCodesResponse,
    responses=ERROR_RESPONSES,
)
def mfa_enable(
    payload: MfaCodeRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> MfaRecoveryCodesResponse:
    principal = service.require_bearer_principal(authorization)
    codes = service.mfa_enable(principal, payload.code)
    service.session.commit()
    return MfaRecoveryCodesResponse(recovery_codes=codes)


@router.post("/mfa/disable", status_code=204, responses=ERROR_RESPONSES)
def mfa_disable(
    payload: MfaCodeRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    principal = service.require_bearer_principal(authorization)
    service.mfa_disable(principal, payload.code)
    service.session.commit()
    return Response(status_code=204)


@router.post(
    "/mfa/recovery-codes",
    response_model=MfaRecoveryCodesResponse,
    responses=ERROR_RESPONSES,
)
def mfa_recovery_codes(
    payload: MfaCodeRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> MfaRecoveryCodesResponse:
    principal = service.require_bearer_principal(authorization)
    codes = service.regenerate_recovery_codes(principal, payload.code)
    service.session.commit()
    return MfaRecoveryCodesResponse(recovery_codes=codes)


@router.post("/mfa/verify", response_model=TokenResponse, responses=ERROR_RESPONSES)
def mfa_verify(
    payload: MfaVerifyRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
    x_forwarded_for: Annotated[str, Header()] = "",
    user_agent: Annotated[str, Header()] = "",
) -> TokenResponse:
    issued = service.verify_mfa(
        payload.challenge_token,
        code=payload.code,
        recovery_code=payload.recovery_code,
        ip=x_forwarded_for or None,
        user_agent=user_agent or None,
    )
    service.session.commit()
    return _token_response(issued)


@router.post("/verify-email", status_code=204, responses=ERROR_RESPONSES)
def verify_email(
    payload: VerifyEmailRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    service.verify_email(payload.token)
    service.session.commit()
    return Response(status_code=204)


@router.post("/resend-verification", status_code=204, responses=ERROR_RESPONSES)
def resend_verification(
    payload: EmailOnlyRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    service.resend_verification(payload.email)
    service.session.commit()
    return Response(status_code=204)


@router.post("/forgot-password", status_code=204, responses=ERROR_RESPONSES)
def forgot_password(
    payload: EmailOnlyRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    service.request_password_reset(payload.email)
    service.session.commit()
    return Response(status_code=204)


@router.post("/reset-password", status_code=204, responses=ERROR_RESPONSES)
def reset_password(
    payload: ResetPasswordRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> Response:
    service.reset_password(payload.token, payload.new_password)
    service.session.commit()
    return Response(status_code=204)


@router.post(
    "/accept-invite",
    response_model=AcceptInviteResponse,
    status_code=200,
    responses=ERROR_RESPONSES,
)
def accept_invite(
    payload: AcceptInviteRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
) -> AcceptInviteResponse:
    result = service.accept_invitation(
        payload.token,
        password=payload.password,
        display_name=payload.display_name,
    )
    service.session.commit()
    return AcceptInviteResponse(
        user_id=result.user_id,
        tenant_id=result.tenant_id,
        tenant_slug=result.tenant_slug,
        created_user=result.created_user,
        session=_token_response(result.session) if result.session is not None else None,
    )


@router.get("/me", response_model=MeResponse, responses=ERROR_RESPONSES)
def me(
    service: Annotated[AuthService, Depends(get_auth_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> MeResponse:
    principal = service.require_bearer_principal(authorization)
    user = service.get_user(principal)
    return _me_response(user, principal)


@router.patch("/me", response_model=MeResponse, responses=ERROR_RESPONSES)
def update_me(
    payload: UpdateMeRequest,
    service: Annotated[AuthService, Depends(get_auth_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> MeResponse:
    principal = service.require_bearer_principal(authorization)
    user = service.update_profile(
        principal, display_name=payload.display_name, profile=payload.profile
    )
    service.session.commit()
    return _me_response(user, principal)


@router.get("/me/sessions", response_model=list[SessionResponse], responses=ERROR_RESPONSES)
def list_sessions(
    service: Annotated[AuthService, Depends(get_auth_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> list[SessionResponse]:
    principal = service.require_bearer_principal(authorization)
    return [_session_response(row) for row in service.list_sessions(principal)]


@router.delete(
    "/me/sessions/{session_id}",
    status_code=204,
    responses=ERROR_RESPONSES,
)
def delete_session(
    session_id: Annotated[uuid.UUID, Path()],
    service: Annotated[AuthService, Depends(get_auth_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    principal = service.require_bearer_principal(authorization)
    service.revoke_session(principal, session_id)
    service.session.commit()
    return Response(status_code=204)


# -- OIDC login (D9/E4-T10) ----------------------------------------------------


@router.get("/oidc/status", response_model=OidcStatusResponse, responses=ERROR_RESPONSES)
def oidc_status(
    service: Annotated[OidcService, Depends(get_oidc_service)],
) -> OidcStatusResponse:
    """Login page probe: show the OIDC button only when a provider is active."""

    return OidcStatusResponse(enabled=service.configured)


@router.get("/oidc/authorize", responses=ERROR_RESPONSES)
def oidc_authorize(
    service: Annotated[OidcService, Depends(get_oidc_service)],
    settings: Annotated[Settings, Depends(get_runtime_settings)],
) -> Response:
    """Start the flow: signed flow cookie + 302 to the provider."""
    if not service.configured:
        from odp_db.oidc_service import OidcNotConfigured

        raise OidcNotConfigured()
    flow = service.new_flow()
    redirect = RedirectResponse(service.authorize_url(flow), status_code=302)
    redirect.headers["Cache-Control"] = "no-store"
    redirect.set_cookie(
        OIDC_FLOW_COOKIE,
        service.encode_flow_cookie(flow),
        max_age=600,
        httponly=True,
        samesite="lax",
        secure=settings.is_production,
        path=_OIDC_FLOW_COOKIE_PATH,
    )
    return redirect


@router.get("/oidc/callback", responses=ERROR_RESPONSES)
def oidc_callback(
    request: Request,
    code: Annotated[str, Query(min_length=1, max_length=1024)],
    state: Annotated[str, Query(min_length=1, max_length=256)],
    service: Annotated[OidcService, Depends(get_oidc_service)],
    settings: Annotated[Settings, Depends(get_runtime_settings)],
    x_forwarded_for: Annotated[str, Header()] = "",
    user_agent: Annotated[str, Header()] = "",
) -> Response:
    """Verify the flow, resolve/provision the identity, hand off to the web page.

    Every failure is a 302 to ``{public_web_url}/oidc/complete?error=<CODE>``
    with a stable code; never a raw IdP error.
    """

    web_base = settings.public_web_url.rstrip("/")
    redirect: RedirectResponse
    try:
        cookie = request.cookies.get(OIDC_FLOW_COOKIE)
        if not cookie:
            from odp_db.oidc_service import OidcFlowError

            raise OidcFlowError()
        flow = service.decode_flow_cookie(cookie, state=state)
        tokens = service.exchange_code(code, flow)
        claims = service.verify_id_token(tokens["id_token"], expected_nonce=flow.nonce)
        issued = service.login_from_claims(
            claims,
            ip=x_forwarded_for or None,
            ua=user_agent or None,
        )
        service.session.commit()
        login_code = service.issue_login_code(
            access_token=issued.access_token,
            refresh_token=issued.refresh_token,
            access_expires_in=issued.access_expires_in,
        )
        service.session.commit()
        redirect = RedirectResponse(
            f"{web_base}/oidc/complete?code={quote(login_code)}", status_code=302
        )
    except AuthServiceError as exc:
        service.session.rollback()
        redirect = RedirectResponse(
            f"{web_base}/oidc/complete?error={quote(exc.code)}", status_code=302
        )
    redirect.headers["Cache-Control"] = "no-store"
    redirect.delete_cookie(OIDC_FLOW_COOKIE, path=_OIDC_FLOW_COOKIE_PATH)
    return redirect


@router.post("/oidc/complete", response_model=TokenResponse, responses=ERROR_RESPONSES)
def oidc_complete(
    payload: OidcCompleteRequest,
    service: Annotated[OidcService, Depends(get_oidc_service)],
) -> TokenResponse:
    """Web BFF trade-in: one-time code → TokenResponse (web then seeds cookies)."""

    redeemed = service.redeem_login_code(payload.code)
    service.session.commit()
    return TokenResponse(
        access_token=redeemed.access_token,
        refresh_token=redeemed.refresh_token,
        access_expires_in=redeemed.access_expires_in,
        session_id=redeemed.session_id,
        user_id=redeemed.user_id,
        tenant_id=redeemed.tenant_id,
        roles=redeemed.roles,
    )


@router.post("/oidc/bind", status_code=204, responses=ERROR_RESPONSES)
def oidc_bind(
    payload: OidcBindRequest,
    auth: Annotated[AuthService, Depends(get_auth_service)],
    service: Annotated[OidcService, Depends(get_oidc_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> Response:
    """Explicit identity binding: bearer user, and the IdP email must match."""

    principal = auth.require_bearer_principal(authorization)
    user = auth._user_of(principal)  # noqa: SLF001  (session-internal lookup, same pattern as revoke)
    tenant_id = principal.tenant_id
    service.bind_identity(user, payload.id_token, tenant_id=tenant_id)
    auth.session.commit()
    return Response(status_code=204)


@router.get(
    "/oidc/identities",
    response_model=list[OidcIdentityResponse],
    responses=ERROR_RESPONSES,
)
def oidc_identities(
    auth: Annotated[AuthService, Depends(get_auth_service)],
    authorization: Annotated[str | None, Header()] = None,
) -> list[OidcIdentityResponse]:
    """External identities bound to the signed-in user (account settings UI)."""

    principal = auth.require_bearer_principal(authorization)
    return [
        OidcIdentityResponse(
            id=item.id,
            issuer=item.issuer,
            subject=item.subject,
            bound_email=item.bound_email,
            created_at=item.created_at,
        )
        for item in auth.oidc_identities(principal)
    ]


# -- helpers -------------------------------------------------------------------


def _token_response(issued: SessionIssued) -> TokenResponse:
    return TokenResponse(
        access_token=issued.access_token,
        refresh_token=issued.refresh_token,
        access_expires_in=issued.access_expires_in,
        session_id=issued.session_id,
        user_id=issued.user_id,
        tenant_id=issued.tenant_id,
        roles=sorted(role.value for role in issued.roles),
    )


def _me_response(user: User, principal: Principal) -> MeResponse:
    return MeResponse(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        status=user.status,
        tenant_id=principal.tenant_id,
        email_verified_at=user.email_verified_at,
        profile=user.profile or {},
        roles=sorted(role.value for role in principal.roles),
        actor_type=principal.actor_type.value,
        grant_id=principal.grant_id,
        grant_scopes=sorted(principal.grant_scopes),
        grant_expires_at=principal.grant_expires_at,
        mfa_enabled=bool(user.mfa_enabled),
        oidc_linked=bool(user.identities),
    )


def _session_response(row: AuthSession) -> SessionResponse:
    def _aware(value: Any) -> Any:
        if value is not None and value.tzinfo is None:
            return value.replace(tzinfo=UTC)
        return value

    return SessionResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        status=row.status,
        created_at=_aware(row.created_at),
        last_seen_at=_aware(row.last_seen_at),
        last_ip=row.last_ip,
        user_agent=row.user_agent,
        expires_at=_aware(row.expires_at),
    )
