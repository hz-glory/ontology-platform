"""SAML IdP configuration and SP-initiated SSO endpoints."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Form, Query, Request
from fastapi.responses import RedirectResponse
from pydantic import Field
from sqlalchemy import select

from odp_api.auth_schemas import TokenResponse
from odp_api.dependencies import PrincipalDep, SessionDep
from odp_api.schemas import ApiModel
from odp_core.settings import get_settings
from odp_db.models import Tenant
from odp_db.saml_service import SamlConfigView, SamlError, SamlService

manage_router = APIRouter(prefix="/api/v1/tenants", tags=["tenants"])
auth_router = APIRouter(prefix="/api/v1/auth/saml", tags=["auth"])


class SaveSamlConfigRequest(ApiModel):
    entity_id: str = Field(min_length=1, max_length=500)
    sso_url: str = Field(min_length=8, max_length=1000)
    idp_entity_id: str = Field(min_length=1, max_length=500)
    certificate_pem: str = Field(min_length=20)
    attribute_map: dict[str, str] = Field(default_factory=dict)
    default_role: str = "viewer"
    enabled: bool = True


class SamlConfigResponse(ApiModel):
    entity_id: str
    sso_url: str
    idp_entity_id: str
    certificate_fingerprint: str
    attribute_map: dict[str, str]
    default_role: str
    enabled: bool


def _response(view: SamlConfigView) -> SamlConfigResponse:
    return SamlConfigResponse(**view.to_dict())


@manage_router.get("/{tenant_id}/saml-config", response_model=SamlConfigResponse)
def get_saml_config(
    tenant_id: uuid.UUID,
    principal: PrincipalDep,
    session: SessionDep,
) -> SamlConfigResponse:
    return _response(SamlService(session).get_config(tenant_id, principal))


@manage_router.put("/{tenant_id}/saml-config", response_model=SamlConfigResponse)
def save_saml_config(
    tenant_id: uuid.UUID,
    body: SaveSamlConfigRequest,
    principal: PrincipalDep,
    session: SessionDep,
) -> SamlConfigResponse:
    view = SamlService(session).save_config(
        tenant_id,
        principal,
        entity_id=body.entity_id,
        sso_url=body.sso_url,
        idp_entity_id=body.idp_entity_id,
        certificate_pem=body.certificate_pem,
        attribute_map=body.attribute_map,
        default_role=body.default_role,
        enabled=body.enabled,
    )
    return _response(view)


@manage_router.delete("/{tenant_id}/saml-config", status_code=204)
def disable_saml_config(
    tenant_id: uuid.UUID,
    principal: PrincipalDep,
    session: SessionDep,
) -> None:
    SamlService(session).disable(tenant_id, principal)


@auth_router.get("/authorize")
def saml_authorize(
    request: Request,
    session: SessionDep,
    tenant: Annotated[str, Query(min_length=1, max_length=100)],
) -> RedirectResponse:
    record = session.scalar(select(Tenant).where(Tenant.slug == tenant))
    if record is None:
        return RedirectResponse("/login?error=TENANT_NOT_FOUND", status_code=302)
    acs_url = f"{get_settings().public_api_url}/api/v1/auth/saml/acs"
    url = SamlService(session).authorize_url(record, acs_url, tenant)
    return RedirectResponse(url, status_code=302)


@auth_router.post("/acs", response_model=TokenResponse)
def saml_acs(
    request: Request,
    session: SessionDep,
    saml_response: Annotated[str, Form(alias="SAMLResponse")],
    relay_state: Annotated[str | None, Form(alias="RelayState")] = None,
) -> TokenResponse:
    if not relay_state:
        raise SamlError("relay state must name the tenant", status_code=400)
    record = session.scalar(select(Tenant).where(Tenant.slug == relay_state))
    if record is None:
        raise SamlError("unknown tenant", status_code=404)
    acs_url = f"{get_settings().public_api_url}/api/v1/auth/saml/acs"
    issued = SamlService(session).verify_and_provision(
        record,
        saml_response,
        acs_url,
        ip=request.client.host if request.client else None,
    )
    return TokenResponse(
        access_token=issued.access_token,
        refresh_token=issued.refresh_token,
        access_expires_in=issued.access_expires_in,
        session_id=issued.session_id,
        user_id=issued.user_id,
        tenant_id=issued.tenant_id,
        roles=list(issued.roles),
    )
