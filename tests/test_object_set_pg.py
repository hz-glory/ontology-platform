"""D5-T4 saved object set acceptance tests (PostgreSQL)."""

from __future__ import annotations

import copy
import os
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.models import Project, Tenant
from odp_db.object_service import ObjectService
from odp_db.object_set_service import (
    ObjectSetNameConflict,
    ObjectSetNotFound,
    ObjectSetRevisionConflict,
    ObjectSetService,
    ObjectSetValidationFailed,
)
from odp_db.ontology_service import ObjectTypeNotFound, OntologyService

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL object set tests",
)

_engine: Engine | None = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None

_DERIVED_PROPERTY = {
    "apiName": "leadTimeWeeks",
    "displayName": "Lead time (weeks)",
    "dataType": {"type": "double"},
    "derived": {
        "language": "cel",
        "expression": "double(leadTimeDays) / 7.0",
    },
}


@dataclass(frozen=True, slots=True)
class ProjectContext:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    other_project_id: uuid.UUID
    principal: Principal


def _engine_or_skip() -> Engine:
    assert _engine is not None
    return _engine


def _session() -> Session:
    return Session(_engine_or_skip(), expire_on_commit=False)


def _require_tables() -> None:
    with _engine_or_skip().connect() as connection:
        if not inspect(connection).has_table("object_sets"):
            pytest.skip("object set migrations are not applied to ODP_TEST_DATABASE_URL")


def _cleanup_tenant(tenant_id: uuid.UUID) -> None:
    with _engine_or_skip().begin() as connection:
        connection.execute(text("ALTER TABLE audit_events DISABLE TRIGGER USER"))
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": tenant_id},
        )
        connection.execute(text("ALTER TABLE audit_events ENABLE TRIGGER USER"))


def _install_ontology(session: Session, project_id: uuid.UUID, principal: Principal) -> None:
    service = OntologyService(session)
    installed = service.install_template(project_id, "retail-supply-chain", principal)
    pack = copy.deepcopy(installed.draft.schema_json)
    supplier = next(
        item for item in pack["spec"]["objectTypes"] if item["apiName"] == "Supplier"
    )
    supplier["properties"].append(copy.deepcopy(_DERIVED_PROPERTY))
    draft = service.put_draft(project_id, pack, installed.draft.revision, principal)
    service.publish(project_id, draft.revision, principal)


@pytest.fixture()
def project_context(request: pytest.FixtureRequest) -> Iterator[ProjectContext]:
    _require_tables()

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    other_project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"d5-set-{tenant_id.hex[:12]}",
                name="D5 Object Set Tenant",
            )
        )
        session.flush()
        session.add_all(
            [
                Project(
                    id=project_id,
                    tenant_id=tenant_id,
                    slug=f"d5-set-{project_id.hex[:12]}",
                    name="D5 Object Set Project",
                ),
                Project(
                    id=other_project_id,
                    tenant_id=tenant_id,
                    slug=f"d5-set-{other_project_id.hex[:12]}",
                    name="D5 Object Set Other Project",
                ),
            ]
        )
        session.commit()

    request.addfinalizer(lambda: _cleanup_tenant(tenant_id))

    principal = Principal(
        subject="d5-object-set-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    with _session() as session:
        _install_ontology(session, project_id, principal)
        _install_ontology(session, other_project_id, principal)

    with _session() as session:
        objects = ObjectService(session)
        for index, (lead_time, status) in enumerate(
            [(10, "active"), (20, "active"), (30, "suspended")],
            start=1,
        ):
            objects.create_object(
                project_id,
                "Supplier",
                {
                    "supplierId": f"SUP-{index}",
                    "name": f"Supplier {index}",
                    "status": status,
                    "riskTier": "low",
                    "leadTimeDays": lead_time,
                },
                principal,
                idempotency_key=f"d5-set-{index}",
            )

    yield ProjectContext(
        tenant_id=tenant_id,
        project_id=project_id,
        other_project_id=other_project_id,
        principal=principal,
    )


def _service(session: Session) -> ObjectSetService:
    return ObjectSetService(session)


def _create(
    context: ProjectContext,
    *,
    api_name: str = "active_suppliers",
    display_name: str = "Active suppliers",
    definition: dict | None = None,
):
    if definition is None:
        definition = {
            "query": "",
            "filters": [{"property": "status", "operator": "eq", "value": "active"}],
            "sorts": [{"property": "leadTimeDays", "direction": "desc"}],
            "columns": ["status", "riskTier", "leadTimeDays"],
        }
    with _session() as session:
        return _service(session).create_object_set(
            context.project_id,
            api_name=api_name,
            display_name=display_name,
            description="Saved for the D5-T4 acceptance run",
            object_type="Supplier",
            definition=definition,
            principal=context.principal,
        )


def test_create_list_get_update_delete_round_trip(project_context: ProjectContext) -> None:
    created = _create(project_context)

    assert created.api_name == "active_suppliers"
    assert created.display_name == "Active suppliers"
    assert created.object_type == "Supplier"
    assert created.revision == 1
    assert created.created_by == project_context.principal.subject
    assert created.definition == {
        "query": "",
        "filters": [{"property": "status", "operator": "eq", "value": "active"}],
        "sorts": [{"property": "leadTimeDays", "direction": "desc"}],
        "columns": ["status", "riskTier", "leadTimeDays"],
    }

    with _session() as session:
        listed = _service(session).list_object_sets(
            project_context.project_id,
            project_context.principal,
        )
        assert [item.id for item in listed] == [created.id]
        fetched = _service(session).get_object_set(
            project_context.project_id,
            created.id,
            project_context.principal,
        )
        assert fetched.id == created.id

    with _session() as session:
        updated = _service(session).update_object_set(
            project_context.project_id,
            created.id,
            display_name="Suspended suppliers",
            description=None,
            object_type="Supplier",
            definition={
                "query": "supplier",
                "filters": [{"property": "status", "operator": "eq", "value": "suspended"}],
                "sorts": [],
                "columns": ["status"],
            },
            expected_revision=1,
            principal=project_context.principal,
        )
    assert updated.revision == 2
    assert updated.display_name == "Suspended suppliers"
    assert updated.description is None
    assert updated.updated_by == project_context.principal.subject
    assert updated.definition["query"] == "supplier"
    assert updated.definition["filters"] == [
        {"property": "status", "operator": "eq", "value": "suspended"}
    ]

    with _session() as session:
        _service(session).delete_object_set(
            project_context.project_id,
            created.id,
            expected_revision=2,
            principal=project_context.principal,
        )

    with _session() as session:
        assert (
            _service(session).list_object_sets(
                project_context.project_id,
                project_context.principal,
            )
            == ()
        )
        with pytest.raises(ObjectSetNotFound):
            _service(session).get_object_set(
                project_context.project_id,
                created.id,
                project_context.principal,
            )


def test_run_applies_filters_sorts_and_pagination(project_context: ProjectContext) -> None:
    created = _create(project_context)

    with _session() as session:
        result = _service(session).run_object_set(
            project_context.project_id,
            created.id,
            project_context.principal,
        )
    assert result.page.total == 2
    assert [item.primary_key for item in result.page.items] == ["SUP-2", "SUP-1"]
    assert [item.data["leadTimeDays"] for item in result.page.items] == [20, 10]

    with _session() as session:
        page = _service(session).run_object_set(
            project_context.project_id,
            created.id,
            project_context.principal,
            limit=1,
            offset=1,
        )
    assert page.page.total == 2
    assert [item.primary_key for item in page.page.items] == ["SUP-1"]


def test_query_text_is_applied_when_running(project_context: ProjectContext) -> None:
    created = _create(
        project_context,
        api_name="supplier_two",
        definition={
            "query": "Supplier 2",
            "filters": [],
            "sorts": [],
            "columns": [],
        },
    )

    with _session() as session:
        result = _service(session).run_object_set(
            project_context.project_id,
            created.id,
            project_context.principal,
        )
    assert [item.primary_key for item in result.page.items] == ["SUP-2"]


def test_filter_by_object_type(project_context: ProjectContext) -> None:
    _create(project_context)

    with _session() as session:
        service = _service(session)
        assert len(
            service.list_object_sets(
                project_context.project_id,
                project_context.principal,
                object_type="Supplier",
            )
        ) == 1
        assert (
            service.list_object_sets(
                project_context.project_id,
                project_context.principal,
                object_type="Order",
            )
            == ()
        )


def test_duplicate_api_name_is_rejected(project_context: ProjectContext) -> None:
    _create(project_context)
    with pytest.raises(ObjectSetNameConflict):
        _create(project_context, display_name="Duplicate")


def test_stale_revision_on_update_is_rejected(project_context: ProjectContext) -> None:
    created = _create(project_context)

    with _session() as session:
        service = _service(session)
        service.update_object_set(
            project_context.project_id,
            created.id,
            display_name="Renamed",
            description=None,
            object_type="Supplier",
            definition={"query": "", "filters": [], "sorts": [], "columns": []},
            expected_revision=1,
            principal=project_context.principal,
        )
    with pytest.raises(ObjectSetRevisionConflict) as excinfo, _session() as session:
        _service(session).update_object_set(
            project_context.project_id,
            created.id,
            display_name="Stale",
            description=None,
            object_type="Supplier",
            definition={"query": "", "filters": [], "sorts": [], "columns": []},
            expected_revision=1,
            principal=project_context.principal,
        )
    assert excinfo.value.details == [{"expectedRevision": 1, "actualRevision": 2}]


def test_stale_revision_on_delete_is_rejected(project_context: ProjectContext) -> None:
    created = _create(project_context)

    with pytest.raises(ObjectSetRevisionConflict), _session() as session:
        _service(session).delete_object_set(
            project_context.project_id,
            created.id,
            expected_revision=2,
            principal=project_context.principal,
        )

    with _session() as session:
        assert (
            _service(session).get_object_set(
                project_context.project_id,
                created.id,
                project_context.principal,
            ).revision
            == 1
        )


def test_unknown_object_type_is_rejected(project_context: ProjectContext) -> None:
    with pytest.raises(ObjectTypeNotFound), _session() as session:
        _service(session).create_object_set(
            project_context.project_id,
            api_name="missing_type",
            display_name="Missing type",
            description=None,
            object_type="Missing",
            definition={"query": "", "filters": [], "sorts": [], "columns": []},
            principal=project_context.principal,
        )


@pytest.mark.parametrize(
    ("definition", "expected_path"),
    [
        (
            {
                "query": "",
                "filters": [{"property": "missing", "operator": "eq", "value": "x"}],
                "sorts": [],
                "columns": [],
            },
            "definition.missing",
        ),
        (
            {
                "query": "",
                "filters": [{"property": "status", "operator": "like", "value": "x"}],
                "sorts": [],
                "columns": [],
            },
            "definition.filters[0].operator",
        ),
        (
            {
                "query": "",
                "filters": [],
                "sorts": [],
                "columns": ["missing"],
            },
            "definition.columns.missing",
        ),
        (
            {
                "query": "",
                "filters": [],
                "sorts": [],
                "columns": ["supplierId"],
            },
            "definition.columns.supplierId",
        ),
        (
            {
                "query": "",
                "filters": [],
                "sorts": [{"property": "missing", "direction": "asc"}],
                "columns": [],
            },
            "definition.missing",
        ),
        (
            {
                "query": "",
                "filters": [],
                "sorts": [{"property": "status", "direction": "sideways"}],
                "columns": [],
            },
            "definition.sorts[0].direction",
        ),
    ],
)
def test_invalid_definitions_are_rejected(
    project_context: ProjectContext,
    definition: dict,
    expected_path: str,
) -> None:
    with pytest.raises(ObjectSetValidationFailed) as excinfo:
        _create(project_context, definition=definition)

    assert [issue.path for issue in excinfo.value.issues] == [expected_path]


def test_derived_property_filter_is_rejected(project_context: ProjectContext) -> None:
    with pytest.raises(ObjectSetValidationFailed) as excinfo:
        _create(
            project_context,
            definition={
                "query": "",
                "filters": [
                    {"property": "leadTimeWeeks", "operator": "gt", "value": "1"}
                ],
                "sorts": [],
                "columns": [],
            },
        )

    assert [issue.code for issue in excinfo.value.issues] == ["INVALID_FILTER"]
    assert "filtering is not supported" in excinfo.value.issues[0].message


def test_unknown_definition_fields_are_rejected(project_context: ProjectContext) -> None:
    with pytest.raises(ObjectSetValidationFailed) as excinfo:
        _create(
            project_context,
            definition={"query": "", "filters": [], "sorts": [], "columns": [], "limit": 5},
        )

    assert [issue.code for issue in excinfo.value.issues] == ["UNKNOWN_FIELD"]


def test_empty_display_name_is_rejected(project_context: ProjectContext) -> None:
    with pytest.raises(ObjectSetValidationFailed) as excinfo:
        _create(project_context, display_name="   ")

    assert [issue.code for issue in excinfo.value.issues] == ["INVALID_DISPLAY_NAME"]


def test_api_name_is_generated_when_omitted(project_context: ProjectContext) -> None:
    created = _create(project_context, api_name="")
    assert created.api_name.startswith("view_")


def test_object_sets_are_isolated_between_projects(
    project_context: ProjectContext,
) -> None:
    created = _create(project_context)

    with _session() as session:
        service = _service(session)
        assert (
            service.list_object_sets(
                project_context.other_project_id,
                project_context.principal,
            )
            == ()
        )
        with pytest.raises(ObjectSetNotFound):
            service.get_object_set(
                project_context.other_project_id,
                created.id,
                project_context.principal,
            )
        with pytest.raises(ObjectSetNotFound):
            service.run_object_set(
                project_context.other_project_id,
                created.id,
                project_context.principal,
            )
        with pytest.raises(ObjectSetNotFound):
            service.delete_object_set(
                project_context.other_project_id,
                created.id,
                expected_revision=1,
                principal=project_context.principal,
            )
