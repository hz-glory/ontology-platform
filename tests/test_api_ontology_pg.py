from __future__ import annotations

import copy
import json
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from odp_api.dependencies import get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import load_document
from odp_db.models import Project, Tenant
from odp_db.session import get_session

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL API tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class ApiContext:
    client: TestClient
    tenant_id: uuid.UUID
    tenant_slug: str
    project_id: uuid.UUID
    principal: Principal


def _load_pack() -> dict[str, Any]:
    pack = load_document(PACK_PATH)
    assert isinstance(pack, dict)
    return pack


def _engine_or_skip() -> Engine:
    if _engine is None:
        pytest.skip("set ODP_TEST_DATABASE_URL to run PostgreSQL API tests")
    return _engine


def _require_ontology_tables() -> None:
    engine = _engine_or_skip()
    with engine.connect() as connection:
        if not inspect(connection).has_table("ontology_versions"):
            pytest.skip("ontology migrations are not applied to ODP_TEST_DATABASE_URL")


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    engine = _engine_or_skip()
    with engine.begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )


@pytest.fixture()
def api_context() -> Iterator[ApiContext]:
    _require_ontology_tables()
    engine = _engine_or_skip()
    session_factory = sessionmaker(
        bind=engine,
        expire_on_commit=False,
        autoflush=False,
        class_=Session,
    )
    tenant_id = uuid.uuid4()
    tenant_slug = f"api-{uuid.uuid4().hex[:10]}"
    with session_factory() as session:
        tenant = Tenant(
            id=tenant_id,
            slug=tenant_slug,
            name="API Test Tenant",
        )
        session.add(tenant)
        session.flush()
        project = Project(
            tenant_id=tenant_id,
            slug="retail-supply-chain",
            name="API Test Project",
        )
        session.add(project)
        session.flush()
        project_id = project.id
        session.commit()

    principal = Principal(
        subject="api-test-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )

    def override_session() -> Iterator[Session]:
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_principal] = lambda: principal
    client = TestClient(app)
    try:
        yield ApiContext(
            client=client,
            tenant_id=tenant_id,
            tenant_slug=tenant_slug,
            project_id=project_id,
            principal=principal,
        )
    finally:
        client.close()
        app.dependency_overrides.pop(get_session, None)
        app.dependency_overrides.pop(get_principal, None)
        _cleanup_tenant(tenant_id)


def _install_template(context: ApiContext) -> dict[str, Any]:
    response = context.client.post(
        f"/api/v1/projects/{context.project_id}/ontology/install-template",
        json={"template": "retail-supply-chain"},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _publish_installed_template(context: ApiContext) -> dict[str, Any]:
    install = _install_template(context)
    revision = install["draft"]["revision"]
    response = context.client.post(
        f"/api/v1/projects/{context.project_id}/ontology/draft/publish",
        headers={"If-Match": f'"{revision}"'},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_publish_proposal_submit_and_approve(api_context: ApiContext) -> None:
    install = _install_template(api_context)
    base = f"/api/v1/projects/{api_context.project_id}/ontology/publish-proposals"

    submitted = api_context.client.post(
        base,
        json={"note": "FDE finished the mapping changes"},
        headers={"If-Match": f'"{install["draft"]["revision"]}"'},
    )
    assert submitted.status_code == 201, submitted.text
    proposal = submitted.json()
    assert proposal["status"] == "pending"
    assert proposal["changeSummary"]["summary"]["total"] >= 1

    listed = api_context.client.get(base)
    assert listed.status_code == 200, listed.text
    assert [item["id"] for item in listed.json()["items"]] == [proposal["id"]]

    approved = api_context.client.post(
        f"{base}/{proposal['id']}/approve",
        json={"note": "looks good"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    assert approved.json()["publishedVersion"] is not None

    listed_again = api_context.client.get(base)
    assert listed_again.json()["items"][0]["status"] == "approved"


def test_api_dev_context_resolves_tenant_and_project(api_context: ApiContext) -> None:
    response = api_context.client.get(
        f"/api/v1/dev/context/{api_context.tenant_slug}/retail-supply-chain"
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["mode"] == "dev"
    assert payload["tenant"]["id"] == str(api_context.tenant_id)
    assert payload["project"]["id"] == str(api_context.project_id)

    missing = api_context.client.get(
        f"/api/v1/dev/context/{api_context.tenant_slug}/does-not-exist"
    )
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "DEV_CONTEXT_NOT_FOUND"


def test_api_install_validate_publish_versions_and_indexes(api_context: ApiContext) -> None:
    pack = _load_pack()
    base = f"/api/v1/projects/{api_context.project_id}/ontology"

    missing = api_context.client.get(f"{base}/draft")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "DRAFT_NOT_FOUND"

    not_published = api_context.client.get(
        f"/api/v1/projects/{api_context.project_id}/object-types"
    )
    assert not_published.status_code == 404
    assert not_published.json()["error"]["code"] == "ONTOLOGY_NOT_PUBLISHED"

    install = _install_template(api_context)
    assert install["draft"]["version"] == 1
    assert install["draft"]["revision"] == 1
    assert install["draft"]["schema"]["metadata"]["name"] == "retail-supply-chain"
    assert install["changed"] is True
    assert {warning["code"] for warning in install["validation"]["warnings"]} >= {
        "TEMPLATE_ROLE_UNBOUND",
        "ACTION_TARGET_AMBIGUOUS",
    }
    install_response = api_context.client.get(f"{base}/draft")
    assert install_response.status_code == 200
    assert install_response.headers["ETag"] == '"1"'

    validate = api_context.client.post(f"{base}/draft/validate")
    assert validate.status_code == 200
    assert validate.json()["ok"] is True

    diff = api_context.client.get(f"{base}/draft/diff")
    assert diff.status_code == 200
    assert diff.json()["summary"]["total"] > 0
    assert len(diff.json()["objectTypes"]["added"]) == 6

    no_match = api_context.client.put(f"{base}/draft", json=pack)
    assert no_match.status_code == 400
    assert no_match.json()["error"]["code"] == "IF_MATCH_REQUIRED"

    updated = api_context.client.put(
        f"{base}/draft",
        json=pack,
        headers={"If-Match": '"1"'},
    )
    assert updated.status_code == 200
    assert updated.json()["revision"] == 2
    assert updated.headers["ETag"] == '"2"'

    stale = api_context.client.put(
        f"{base}/draft",
        json=pack,
        headers={"If-Match": '"1"'},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"

    published = api_context.client.post(
        f"{base}/draft/publish",
        headers={"If-Match": '"2"'},
    )
    assert published.status_code == 200
    payload = published.json()
    assert payload["published"]["version"] == 1
    assert payload["draft"]["version"] == 2
    assert payload["draft"]["revision"] == 3
    assert published.headers["ETag"] == '"3"'
    assert payload["validation"]["ok"] is True
    assert payload["diff"]["summary"]["total"] > 0

    versions = api_context.client.get(f"{base}/versions")
    assert versions.status_code == 200
    assert [(item["version"], item["status"]) for item in versions.json()["versions"]] == [
        (2, "draft"),
        (1, "published"),
    ]

    version = api_context.client.get(f"{base}/versions/1")
    assert version.status_code == 200
    assert version.json()["schema"]["metadata"]["version"] == "0.1.0"

    object_types = api_context.client.get(f"/api/v1/projects/{api_context.project_id}/object-types")
    assert object_types.status_code == 200
    object_payload = object_types.json()["objectTypes"]
    assert len(object_payload) == 6
    order = next(item for item in object_payload if item["apiName"] == "Order")
    assert order["primaryKey"] == "orderId"
    assert order["titleKey"] == "orderNumber"

    order_detail = api_context.client.get(
        f"/api/v1/projects/{api_context.project_id}/object-types/Order"
    )
    assert order_detail.status_code == 200
    assert order_detail.json()["config"]["displayName"] == "Order"

    missing_object_type = api_context.client.get(
        f"/api/v1/projects/{api_context.project_id}/object-types/DoesNotExist"
    )
    assert missing_object_type.status_code == 404
    assert missing_object_type.json()["error"]["code"] == "OBJECT_TYPE_NOT_FOUND"

    link_types = api_context.client.get(f"/api/v1/projects/{api_context.project_id}/link-types")
    assert link_types.status_code == 200
    assert len(link_types.json()["linkTypes"]) == 6

    action_types = api_context.client.get(f"/api/v1/projects/{api_context.project_id}/action-types")
    assert action_types.status_code == 200
    actions = action_types.json()["actionTypes"]
    assert len(actions) == 5
    assign = next(item for item in actions if item["apiName"] == "AssignSupplier")
    assert assign["targetObjectType"] is None

    approve = api_context.client.get(
        f"/api/v1/projects/{api_context.project_id}/action-types/ApproveRefund"
    )
    assert approve.status_code == 200
    assert approve.json()["targetObjectType"] == "Refund"

    exported = api_context.client.get(f"{base}/export?format=json&version=1")
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("application/json")
    assert json.loads(exported.text)["metadata"]["name"] == "retail-supply-chain"


def test_api_import_rollback_and_discard(api_context: ApiContext) -> None:
    pack = _load_pack()
    base = f"/api/v1/projects/{api_context.project_id}/ontology"
    published = _publish_installed_template(api_context)
    draft_revision = published["draft"]["revision"]

    missing_match = api_context.client.post(
        f"{base}/import",
        json={"content": yaml.safe_dump(pack), "format": "yaml"},
    )
    assert missing_match.status_code == 409
    assert missing_match.json()["error"]["code"] == "VERSION_CONFLICT"

    imported = api_context.client.post(
        f"{base}/import",
        json={"content": yaml.safe_dump(pack), "format": "yaml"},
        headers={"If-Match": f'"{draft_revision}"'},
    )
    assert imported.status_code == 200
    assert imported.json()["revision"] == draft_revision + 1

    invalid = api_context.client.post(
        f"{base}/import",
        json={"content": '{"foo": "bar"}', "format": "json"},
        headers={"If-Match": f'"{draft_revision + 1}"'},
    )
    assert invalid.status_code == 422
    assert invalid.json()["error"]["code"] == "ONTOLOGY_INVALID"

    rollback = api_context.client.post(
        f"{base}/versions/1/rollback",
        headers={"If-Match": f'"{draft_revision + 1}"'},
    )
    assert rollback.status_code == 200
    assert rollback.json()["revision"] == draft_revision + 2
    assert rollback.json()["changeSummary"] == {"rollbackFromVersion": 1}

    discarded = api_context.client.post(
        f"{base}/draft/discard",
        headers={"If-Match": f'"{draft_revision + 2}"'},
    )
    assert discarded.status_code == 204

    missing = api_context.client.get(f"{base}/draft")
    assert missing.status_code == 404
    assert missing.json()["error"]["code"] == "DRAFT_NOT_FOUND"


def test_api_object_manual_entry_flow(api_context: ApiContext) -> None:
    _publish_installed_template(api_context)
    base = f"/api/v1/projects/{api_context.project_id}/objects/Order"
    data = {
        "orderId": "O-1",
        "orderNumber": "ORD-1001",
        "status": "draft",
        "totalAmount": {"amount": "120.00", "currency": "CNY"},
        "createdAt": "2026-10-28T10:00:00Z",
    }

    created = api_context.client.post(
        base,
        json={"data": data},
        headers={"Idempotency-Key": "api-create-1"},
    )
    assert created.status_code == 201, created.text
    assert created.headers["ETag"] == '"1"'
    created_payload = created.json()
    assert created_payload["objectType"] == "Order"
    assert created_payload["primaryKey"] == "O-1"
    assert created_payload["title"] == "ORD-1001"
    assert created_payload["revision"] == 1

    replay = api_context.client.post(
        base,
        json={"data": data},
        headers={"Idempotency-Key": "api-create-1"},
    )
    assert replay.status_code == 201
    assert replay.json()["id"] == created_payload["id"]

    conflict = api_context.client.post(
        base,
        json={"data": {**data, "orderNumber": "ORD-2002"}},
        headers={"Idempotency-Key": "api-create-1"},
    )
    assert conflict.status_code == 409
    assert conflict.json()["error"]["code"] == "ACTION_ALREADY_EXECUTED"

    listed = api_context.client.get(base, params={"q": "ORD-1001"})
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == created_payload["id"]

    detail = api_context.client.get(f"{base}/O-1")
    assert detail.status_code == 200
    assert detail.headers["ETag"] == '"1"'

    missing_match = api_context.client.patch(
        f"{base}/O-1",
        json={"data": {"status": "submitted"}},
        headers={"Idempotency-Key": "api-update-1"},
    )
    assert missing_match.status_code == 400
    assert missing_match.json()["error"]["code"] == "IF_MATCH_REQUIRED"

    updated = api_context.client.patch(
        f"{base}/O-1",
        json={"data": {"status": "submitted"}},
        headers={"If-Match": '"1"', "Idempotency-Key": "api-update-1"},
    )
    assert updated.status_code == 200
    assert updated.headers["ETag"] == '"2"'
    assert updated.json()["data"]["status"] == "submitted"

    stale = api_context.client.patch(
        f"{base}/O-1",
        json={"data": {"status": "fulfilled"}},
        headers={"If-Match": '"1"', "Idempotency-Key": "api-update-stale"},
    )
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "VERSION_CONFLICT"
    assert stale.json()["error"]["details"] == [{"expectedRevision": 1, "actualRevision": 2}]

    archived = api_context.client.delete(
        f"{base}/O-1",
        headers={"If-Match": '"2"', "Idempotency-Key": "api-archive-1"},
    )
    assert archived.status_code == 200
    assert archived.json()["deletedAt"] is not None

    missing_after_archive = api_context.client.get(f"{base}/O-1")
    assert missing_after_archive.status_code == 404
    assert missing_after_archive.json()["error"]["code"] == "OBJECT_NOT_FOUND"

    listed_after_archive = api_context.client.get(base)
    assert listed_after_archive.status_code == 200
    assert listed_after_archive.json()["total"] == 0


def test_publish_api_blocks_destructive_change_with_instances(
    api_context: ApiContext,
) -> None:
    _publish_installed_template(api_context)

    created = api_context.client.post(
        f"/api/v1/projects/{api_context.project_id}/objects/Order",
        headers={"Idempotency-Key": "guard-api-order"},
        json={
            "data": {
                "orderId": "O-GUARD",
                "orderNumber": "ORD-GUARD",
                "status": "draft",
                "totalAmount": {"amount": "10.00", "currency": "CNY"},
                "createdAt": "2026-10-29T10:00:00Z",
            }
        },
    )
    assert created.status_code == 201, created.text

    draft = api_context.client.get(f"/api/v1/projects/{api_context.project_id}/ontology/draft")
    assert draft.status_code == 200, draft.text
    revision = draft.json()["revision"]
    pack = copy.deepcopy(draft.json()["schema"])
    order = next(item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Order")
    order["properties"] = [
        item for item in order["properties"] if item["apiName"] != "promisedDeliveryDate"
    ]

    saved = api_context.client.put(
        f"/api/v1/projects/{api_context.project_id}/ontology/draft",
        headers={"If-Match": f'"{revision}"'},
        json=pack,
    )
    assert saved.status_code == 200, saved.text
    saved_revision = saved.json()["revision"]

    validation = api_context.client.post(
        f"/api/v1/projects/{api_context.project_id}/ontology/draft/validate"
    )
    assert validation.status_code == 200, validation.text
    errors = validation.json()["errors"]
    match = [issue for issue in errors if issue["code"] == "PROPERTY_REMOVED_WITH_INSTANCES"]
    assert len(match) == 1
    assert match[0]["path"] == "ObjectType.Order.properties.promisedDeliveryDate"
    assert match[0]["stage"] == "data_compatibility"

    publish = api_context.client.post(
        f"/api/v1/projects/{api_context.project_id}/ontology/draft/publish",
        headers={"If-Match": f'"{saved_revision}"'},
    )
    assert publish.status_code == 422, publish.text
    error = publish.json()["error"]
    assert error["code"] == "ONTOLOGY_INVALID"
    assert any(detail["code"] == "PROPERTY_REMOVED_WITH_INSTANCES" for detail in error["details"])
