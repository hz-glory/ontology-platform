"""SAML 2.0 SP configuration, signature verification, and JIT provisioning."""

from __future__ import annotations

import uuid
from base64 import b64decode
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, cast
from urllib.parse import quote, urlencode

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from lxml import etree
from signxml import XMLVerifier
from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES, ActorType, Role
from odp_core.ids import uuid7
from odp_db.auth_service import AuthService
from odp_db.models import (
    AuditEvent,
    Membership,
    SamlConfig,
    Tenant,
    User,
)

NS_ASSERTION = "urn:oasis:names:tc:SAML:2.0:assertion"
NS_PROTOCOL = "urn:oasis:names:tc:SAML:2.0:protocol"


class SamlError(ValueError):
    status_code = 400
    code = "SAML_ERROR"

    def __init__(self, message: str, *, code: str | None = None, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        if code:
            self.code = code
        if status_code:
            self.status_code = status_code


@dataclass(frozen=True, slots=True)
class SamlConfigView:
    id: uuid.UUID
    tenant_id: uuid.UUID
    entity_id: str
    sso_url: str
    idp_entity_id: str
    certificate_fingerprint: str
    attribute_map: dict[str, str]
    default_role: str
    enabled: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "tenantId": str(self.tenant_id),
            "entityId": self.entity_id,
            "ssoUrl": self.sso_url,
            "idpEntityId": self.idp_entity_id,
            "certificateFingerprint": self.certificate_fingerprint,
            "attributeMap": dict(self.attribute_map),
            "defaultRole": self.default_role,
            "enabled": self.enabled,
        }


@dataclass(frozen=True, slots=True)
class SamlAssertion:
    email: str
    role: str
    display_name: str | None
    name_id: str
    issuer: str


def _localname(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def _text(element: etree._Element | None) -> str | None:
    if element is None or element.text is None:
        return None
    value = element.text.strip()
    return value or None


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


class SamlService:
    def __init__(self, session: Session) -> None:
        self.session = session

    # -- configuration -----------------------------------------------------

    def get_config(self, tenant_id: uuid.UUID, principal: Principal) -> SamlConfigView:
        require_role(principal, MANAGER_ROLES)
        record = self._config(tenant_id)
        if record is None:
            raise SamlError("SAML is not configured", code="SAML_NOT_CONFIGURED", status_code=404)
        return self._view(record)

    def save_config(
        self,
        tenant_id: uuid.UUID,
        principal: Principal,
        *,
        entity_id: str,
        sso_url: str,
        idp_entity_id: str,
        certificate_pem: str,
        attribute_map: dict[str, str],
        default_role: str,
        enabled: bool,
    ) -> SamlConfigView:
        require_role(principal, MANAGER_ROLES)
        clean_entity = entity_id.strip()
        clean_sso = sso_url.strip()
        clean_idp = idp_entity_id.strip()
        if not clean_entity or not clean_sso.startswith("https://") or not clean_idp:
            raise SamlError("entityId, https ssoUrl and idpEntityId are required")
        try:
            x509.load_pem_x509_certificate(certificate_pem.encode("utf-8"))
        except ValueError as exc:
            raise SamlError("certificate must be a PEM X.509 certificate") from exc
        try:
            role = Role(default_role)
        except ValueError as exc:
            raise SamlError(f"unknown default role: {default_role}") from exc
        if role not in MANAGER_ROLES and role not in {Role.VIEWER, Role.OPERATOR, Role.BUILDER, Role.AUDITOR}:
            raise SamlError("invalid default role")
        clean_map = {
            str(key): str(value).strip()
            for key, value in attribute_map.items()
            if isinstance(key, str) and isinstance(value, str) and value.strip()
        }
        record = self._config(tenant_id)
        if record is None:
            record = SamlConfig(id=uuid7(), tenant_id=tenant_id)
            self.session.add(record)
        record.entity_id = clean_entity[:500]
        record.sso_url = clean_sso[:1000]
        record.idp_entity_id = clean_idp[:500]
        record.certificate_pem = certificate_pem.strip()
        record.attribute_map = clean_map
        record.default_role = role.value
        record.enabled = enabled
        self._audit(
            tenant_id,
            principal,
            "saml.config_updated",
            str(record.id),
            {"entityId": clean_entity, "enabled": enabled},
        )
        self.session.commit()
        return self._view(record)

    def disable(self, tenant_id: uuid.UUID, principal: Principal) -> None:
        require_role(principal, MANAGER_ROLES)
        record = self._config(tenant_id)
        if record is None:
            return
        record.enabled = False
        self._audit(tenant_id, principal, "saml.config_disabled", str(record.id), {})
        self.session.commit()

    # -- SP-initiated login ------------------------------------------------

    def authorize_url(self, tenant: Tenant, acs_url: str, relay_state: str) -> str:
        record = self._config(tenant.id)
        if record is None or not record.enabled:
            raise SamlError("SAML SSO is not enabled for this tenant", status_code=404)
        request_id = f"_{uuid.uuid4().hex}"
        instant = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        request_xml = (
            f'<samlp:AuthnRequest xmlns:samlp="{NS_PROTOCOL}" '
            f'xmlns:saml="{NS_ASSERTION}" ID="{request_id}" Version="2.0" '
            f'IssueInstant="{instant}" Destination="{record.sso_url}" '
            f'AssertionConsumerServiceURL="{acs_url}" ProtocolBinding="urn:oasis:names:tc:SAML:2.0:bindings:HTTP-POST">'
            f'<saml:Issuer>{record.entity_id}</saml:Issuer>'
            f'<samlp:NameIDPolicy Format="urn:oasis:names:tc:SAML:1.1:nameid-format:emailAddress" AllowCreate="true"/>'
            f"</samlp:AuthnRequest>"
        )
        from zlib import DEFLATED, compressobj

        compressor = compressobj(9, DEFLATED, -15)
        deflated = compressor.compress(request_xml.encode("utf-8")) + compressor.flush()
        from base64 import b64encode

        encoded = b64encode(deflated).decode("ascii")
        sep = "&" if "?" in record.sso_url else "?"
        return f"{record.sso_url}{sep}" + urlencode(
            {
                "SAMLRequest": encoded,
                "RelayState": relay_state,
            },
            quote_via=quote,
        )

    def verify_and_provision(
        self,
        tenant: Tenant,
        saml_response: str,
        acs_url: str,
        *,
        ip: str | None = None,
    ):
        record = self._config(tenant.id)
        if record is None or not record.enabled:
            raise SamlError("SAML SSO is not enabled for this tenant", status_code=404)
        try:
            raw = b64decode(saml_response, validate=True)
            root = etree.fromstring(raw)
            verify_result = XMLVerifier().verify(root, x509_cert=record.certificate_pem)
            first = verify_result[0] if isinstance(verify_result, list) else verify_result
            signed = cast(etree._Element, first.signed_xml)
            assert signed is not None
        except Exception as exc:
            raise SamlError("SAML signature verification failed", status_code=401) from exc

        assertion = signed
        if _localname(signed.tag) == "Response":
            candidates = signed.findall(f".//{{{NS_ASSERTION}}}Assertion")
            if not candidates:
                raise SamlError("SAML response contains no assertion", status_code=401)
            assertion = candidates[0]
        if _localname(assertion.tag) != "Assertion":
            raise SamlError("unexpected SAML element", status_code=401)

        issuer = _text(assertion.find(f"{{{NS_ASSERTION}}}Issuer"))
        if issuer != record.idp_entity_id:
            raise SamlError("SAML issuer mismatch", status_code=401)
        conditions = assertion.find(f"{{{NS_ASSERTION}}}Conditions")
        if conditions is not None:
            now = datetime.now(UTC)
            not_before = _parse_time(conditions.get("NotBefore"))
            not_after = _parse_time(conditions.get("NotOnOrAfter"))
            if not_before and now + timedelta(seconds=60) < not_before:
                raise SamlError("SAML assertion is not yet valid", status_code=401)
            if not_after and now >= not_after:
                raise SamlError("SAML assertion has expired", status_code=401)
            audiences = {
                (item.text or "").strip()
                for item in conditions.findall(f".//{{{NS_ASSERTION}}}Audience")
            }
            if audiences and record.entity_id not in audiences:
                raise SamlError("SAML audience mismatch", status_code=401)
        subject = assertion.find(f"{{{NS_ASSERTION}}}Subject")
        name_id = _text(subject.find(f"{{{NS_ASSERTION}}}NameID")) if subject is not None else None
        if not name_id:
            raise SamlError("SAML assertion has no NameID", status_code=401)

        attributes: dict[str, str] = {}
        for attribute in assertion.findall(f".//{{{NS_ASSERTION}}}Attribute"):
            name = attribute.get("Name")
            value = _text(attribute.find(f"{{{NS_ASSERTION}}}AttributeValue"))
            if name and value:
                attributes[name] = value
        email = attributes.get(record.attribute_map.get("email", ""), name_id)
        if "@" not in email:
            raise SamlError("SAML email attribute is invalid", status_code=401)
        role_value = attributes.get(record.attribute_map.get("role", ""), record.default_role)
        try:
            role = Role(role_value)
        except ValueError:
            role = Role(record.default_role)
        display_name = attributes.get(record.attribute_map.get("displayName", ""))

        user = self.session.scalar(select(User).where(User.email == email.lower()))
        if user is None:
            user = User(id=uuid7(), email=email.lower(), status="active", email_verified_at=datetime.now(UTC))
            self.session.add(user)
            self.session.flush()
        if display_name:
            user.display_name = display_name[:255]
        membership = self.session.scalar(
            select(Membership).where(Membership.tenant_id == tenant.id, Membership.user_id == user.id)
        )
        if membership is None:
            membership = Membership(id=uuid7(), tenant_id=tenant.id, user_id=user.id, role=role.value)
            self.session.add(membership)
        else:
            membership.role = role.value
        membership.status = "active"
        user.status = "active"
        self.session.flush()
        system = Principal(
            subject=email, actor_type=ActorType.USER, roles=frozenset({role}), tenant_id=tenant.id
        )
        self._audit(
            tenant.id,
            system,
            "saml.user_provisioned",
            str(user.id),
            {"userName": email, "role": role.value},
        )
        self.session.commit()
        return AuthService(self.session).issue_sso_session(user, tenant.id, ip=ip)

    # -- helpers -----------------------------------------------------------

    def _config(self, tenant_id: uuid.UUID) -> SamlConfig | None:
        return self.session.scalar(select(SamlConfig).where(SamlConfig.tenant_id == tenant_id))

    @staticmethod
    def _view(record: SamlConfig) -> SamlConfigView:
        try:
            cert = x509.load_pem_x509_certificate(record.certificate_pem.encode("utf-8"))
            fingerprint = cert.fingerprint(hashes.SHA256()).hex()
        except Exception:
            fingerprint = "invalid"
        return SamlConfigView(
            id=record.id,
            tenant_id=record.tenant_id,
            entity_id=record.entity_id,
            sso_url=record.sso_url,
            idp_entity_id=record.idp_entity_id,
            certificate_fingerprint=fingerprint,
            attribute_map=dict(record.attribute_map),
            default_role=record.default_role,
            enabled=record.enabled,
        )

    def _audit(
        self,
        tenant_id: uuid.UUID,
        principal: Principal,
        event_type: str,
        resource_id: str,
        after: dict[str, Any],
    ) -> None:
        self.session.add(
            AuditEvent(
                tenant_id=tenant_id,
                project_id=None,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type=event_type,
                resource_type="saml_config",
                resource_id=resource_id,
                before=None,
                after=after,
                event_metadata=None,
            )
        )
