"""PostgreSQL acceptance for generated typed SDKs (R4-3)."""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.models import Project, Tenant
from odp_db.ontology_service import OntologyService
from odp_db.sdk_service import SDKService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL SDK tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


def _session() -> Session:
    assert _engine is not None
    return Session(_engine, expire_on_commit=False)


@dataclass(frozen=True, slots=True)
class Context:
    project_id: uuid.UUID
    principal: Principal


@pytest.fixture()
def context() -> Iterator[Context]:
    assert _engine is not None
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    principal = Principal(
        subject="sdk-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        session.add(Tenant(id=tenant_id, slug=f"sdk-{tenant_id.hex[:10]}", name="SDK Tenant"))
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"sdk-{project_id.hex[:10]}",
                name="SDK Project",
            )
        )
        session.commit()
        service = OntologyService(session)
        installed = service.install_template(project_id, "retail-supply-chain", principal)
        service.publish(project_id, installed.draft.revision, principal)
    try:
        yield Context(project_id, principal)
    finally:
        with _engine.begin() as connection:
            connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
            connection.execute(
                text("DELETE FROM tenants WHERE id = :tenant_id"), {"tenant_id": tenant_id}
            )
            connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def test_generate_typescript_sdk(context: Context) -> None:
    with _session() as session:
        code = SDKService(session).generate(
            context.project_id, context.principal, language="typescript"
        )
    assert "export interface Order" in code
    assert "export interface ApproveRefundInput" in code
    assert "class OdpClient" in code
    assert "executeApproveRefund" in code


def test_generate_python_sdk(context: Context) -> None:
    with _session() as session:
        code = SDKService(session).generate(
            context.project_id, context.principal, language="python"
        )
    assert "class Order:" in code
    assert "class ApproveRefundInput:" in code
    assert "def list_order" in code
    assert "def execute_approve_refund" in code


def test_generate_version_bound_osdk_package(context: Context) -> None:
    import io
    import json
    import zipfile

    with _session() as session:
        service = SDKService(session)
        name, archive = service.generate_package(
            context.project_id, context.principal, language="python"
        )
    assert name == "odp-sdk-v1-python"
    with zipfile.ZipFile(io.BytesIO(archive)) as bundle:
        files = set(bundle.namelist())
        assert {"manifest.json", "README.md", "pyproject.toml", "odp_sdk/client.py"} <= files
        manifest = json.loads(bundle.read("manifest.json"))
        assert manifest["ontologyVersion"] == 1
        assert manifest["sdkVersion"] == "0.1.1"
        code = bundle.read("odp_sdk/client.py").decode()
        assert "def list_links" in code
        assert "def run_query" in code


def test_sdk_distribution_manifest_versions_and_subscriptions(context: Context) -> None:
    with _session() as session:
        service = SDKService(session)
        versions = service.list_versions(context.project_id, context.principal)
        assert versions and versions[0]["version"] >= 1
        pinned = versions[0]["version"]

        manifest = service.distribution_manifest(
            context.project_id,
            context.principal,
            language="typescript",
            version=pinned,
        )
        assert manifest["registry"] == "npm"
        assert len(manifest["sha256"]) == 64
        assert manifest["sdkVersion"] == f"0.1.{pinned}"

        subscription = service.create_subscription(
            context.project_id,
            context.principal,
            version=pinned,
            channel="customer-prod",
        )
        assert subscription["version"] == pinned
        listed = service.list_subscriptions(context.project_id, context.principal)
        assert any(item["id"] == subscription["id"] for item in listed)

        from odp_db.sdk_service import SdkVersionNotFound

        try:
            service.generate_package(
                context.project_id, context.principal, language="python", version=9999
            )
        except SdkVersionNotFound:
            pass
        else:
            raise AssertionError("missing version must be rejected")
