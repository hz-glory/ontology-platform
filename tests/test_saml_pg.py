"""PostgreSQL tests for SAML SSO configuration and JIT provisioning."""

from __future__ import annotations

import base64
import os
import uuid
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from lxml import etree
from signxml import XMLSigner, methods
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ids import uuid7
from odp_db.models import AuditEvent, Membership, Tenant, User
from odp_db.saml_service import SamlService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(DATABASE_URL is None, reason="set ODP_TEST_DATABASE_URL")
_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@pytest.fixture()
def context() -> Iterator[tuple[uuid.UUID, Principal, str]]:
    assert _engine is not None
    with _engine.connect() as connection:
        if not inspect(connection).has_table("saml_configs"):
            pytest.skip("SAML migrations are not applied")
    tenant_id = uuid7()
    with Session(_engine, expire_on_commit=False) as session:
        session.add(Tenant(id=tenant_id, slug=f"saml-{tenant_id.hex[:10]}", name="SAML Test"))
        session.commit()
    principal = Principal(
        subject="saml-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    try:
        yield tenant_id, principal, f"saml-{tenant_id.hex[:10]}"
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM audit_events WHERE tenant_id = :t"), {"t": tenant_id})
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
            connection.execute(text("DELETE FROM tenants WHERE id = :t"), {"t": tenant_id})


def _certificate() -> tuple[rsa.RSAPrivateKey, str]:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test-idp")])
    now = datetime.now(UTC)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(1)
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .sign(key, hashes.SHA256())
    )
    return key, cert.public_bytes(serialization.Encoding.PEM).decode("utf-8")


def _signed_response(
    key: rsa.RSAPrivateKey,
    cert: x509.Certificate,
    *,
    email: str,
    issuer: str,
    audience: str,
) -> str:
    now = datetime.now(UTC)
    instant = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    until = (now + timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ")
    xml = (
        f'<saml:Assertion xmlns:saml="urn:oasis:names:tc:SAML:2.0:assertion" '
        f'ID="_assertion" IssueInstant="{instant}" Version="2.0">'
        f"<saml:Issuer>{issuer}</saml:Issuer>"
        '<saml:Subject><saml:NameID>fallback@example.com</saml:NameID></saml:Subject>'
        f'<saml:Conditions NotBefore="{instant}" NotOnOrAfter="{until}">'
        f'<saml:AudienceRestriction><saml:Audience>{audience}</saml:Audience></saml:AudienceRestriction>'
        "</saml:Conditions>"
        "<saml:AttributeStatement>"
        f'<saml:Attribute Name="email"><saml:AttributeValue>{email}</saml:AttributeValue></saml:Attribute>'
        '<saml:Attribute Name="role"><saml:AttributeValue>operator</saml:AttributeValue></saml:Attribute>'
        "</saml:AttributeStatement>"
        "</saml:Assertion>"
    )
    root = etree.Element(
        "{urn:oasis:names:tc:SAML:2.0:protocol}Response",
        nsmap={
            "samlp": "urn:oasis:names:tc:SAML:2.0:protocol",
            "saml": "urn:oasis:names:tc:SAML:2.0:assertion",
        },
        ID="_r1",
        Version="2.0",
        IssueInstant=instant,
    )
    root.append(etree.fromstring(xml))
    signed = XMLSigner(
        method=methods.enveloped,
        signature_algorithm="rsa-sha256",
        digest_algorithm="sha256",
    ).sign(root, key=key, cert=[cert], reference_uri="_r1")
    return base64.b64encode(etree.tostring(signed)).decode("ascii")


def test_saml_config_authorize_and_jit_provisioning(
    context: tuple[uuid.UUID, Principal, str],
) -> None:
    tenant_id, principal, slug = context
    assert _engine is not None
    key, pem = _certificate()
    cert = x509.load_pem_x509_certificate(pem.encode("utf-8"))
    with Session(_engine, expire_on_commit=False) as session:
        service = SamlService(session)
        config = service.save_config(
            tenant_id,
            principal,
            entity_id=f"http://localhost:3100/saml/{slug}",
            sso_url="https://idp.example.com/sso",
            idp_entity_id="https://idp.example.com/metadata",
            certificate_pem=pem,
            attribute_map={"email": "email", "role": "role", "displayName": "displayName"},
            default_role="viewer",
            enabled=True,
        )
        assert config.enabled is True
        url = service.authorize_url(
            session.get(Tenant, tenant_id),  # type: ignore[arg-type]
            "https://api.example.com/api/v1/auth/saml/acs",
            slug,
        )
        assert "SAMLRequest=" in url

    response = _signed_response(
        key,
        cert,
        email="saml-user@example.com",
        issuer="https://idp.example.com/metadata",
        audience=f"http://localhost:3100/saml/{slug}",
    )
    with Session(_engine, expire_on_commit=False) as session:
        tenant = session.get(Tenant, tenant_id)
        issued = SamlService(session).verify_and_provision(
            tenant,  # type: ignore[arg-type]
            response,
            "https://api.example.com/api/v1/auth/saml/acs",
        )
    assert issued.user_id is not None
    with Session(_engine, expire_on_commit=False) as session:
        user = session.scalar(select(User).where(User.email == "saml-user@example.com"))
        assert user is not None
        membership = session.scalar(
            select(Membership).where(Membership.tenant_id == tenant_id, Membership.user_id == user.id)
        )
        assert membership is not None
        assert membership.role == "operator"
        events = list(
            session.scalars(
                select(AuditEvent).where(
                    AuditEvent.tenant_id == tenant_id,
                    AuditEvent.event_type == "saml.user_provisioned",
                )
            )
        )
        assert len(events) == 1
