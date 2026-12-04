from __future__ import annotations

import copy
import json
import os
import threading
import uuid
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlalchemy import create_engine, func, inspect, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import diff_packs, load_document
from odp_db.models import (
    ActionTypeIndex,
    AuditEvent,
    LinkTypeIndex,
    ObjectTypeIndex,
    OntologyVersion,
    Project,
    Tenant,
)
from odp_db.ontology_service import (
    DraftNotFound,
    OntologyInvalid,
    OntologyService,
    ProjectNotFound,
    RevisionConflict,
    TemplateConflict,
)
from odp_db.seed import seed_demo

DATABASE_URL = os.environ.get("ODP_TEST_DATABASE_URL")
PACK_PATH = (
    Path(__file__).resolve().parents[1] / "schema" / "examples" / "retail-supply-chain.pack.yaml"
)

pytestmark = pytest.mark.skipif(
    DATABASE_URL is None,
    reason="set ODP_TEST_DATABASE_URL to run PostgreSQL ontology service tests",
)

_engine = create_engine(DATABASE_URL, pool_pre_ping=True) if DATABASE_URL else None


@dataclass(frozen=True, slots=True)
class ProjectContext:
    tenant_id: uuid.UUID
    project_id: uuid.UUID
    principal: Principal


def _engine_or_skip() -> Engine:
    assert _engine is not None
    return _engine


def _session() -> Session:
    return Session(_engine_or_skip(), expire_on_commit=False)


def _load_pack() -> dict[str, Any]:
    pack = load_document(PACK_PATH)
    assert isinstance(pack, dict)
    return pack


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


def _require_ontology_tables() -> None:
    engine = _engine_or_skip()
    with engine.connect() as connection:
        if not inspect(connection).has_table("ontology_versions"):
            pytest.skip("ontology migrations are not applied to ODP_TEST_DATABASE_URL")


@pytest.fixture()
def project_context() -> Iterator[ProjectContext]:
    _require_ontology_tables()

    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()
    with _session() as session:
        session.add(
            Tenant(
                id=tenant_id,
                slug=f"t4-{tenant_id.hex[:12]}",
                name="T4 Test Tenant",
            )
        )
        session.flush()
        session.add(
            Project(
                id=project_id,
                tenant_id=tenant_id,
                slug=f"t4-{project_id.hex[:12]}",
                name="T4 Test Project",
            )
        )
        session.commit()

    principal = Principal(
        subject="t4-test-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
    )
    try:
        yield ProjectContext(
            tenant_id=tenant_id,
            project_id=project_id,
            principal=principal,
        )
    finally:
        _cleanup_tenant(tenant_id)


def test_publish_embeds_value_type_config_in_object_index(
    project_context: ProjectContext,
) -> None:
    pack = _load_pack()
    pack["spec"]["valueTypes"] = [
        {
            "apiName": "percent",
            "displayName": "百分比",
            "baseType": "double",
            "minimum": 0,
            "maximum": 1,
        }
    ]
    prop = next(
        item
        for item in pack["spec"]["objectTypes"][0]["properties"]
        if item["apiName"] == "status"
    )
    prop["valueType"] = "percent"
    prop["dataType"] = {"type": "double"}
    prop.pop("required", None)
    prop["default"] = 0.0

    with _session() as session:
        service = OntologyService(session)
        draft = service.import_pack(
            project_context.project_id, pack, None, project_context.principal
        )
        result = service.publish(
            project_context.project_id,
            draft.revision,
            project_context.principal,
        )
        assert result.validation.ok

        index = session.scalar(
            select(ObjectTypeIndex).where(
                ObjectTypeIndex.version_id == result.published.id,
                ObjectTypeIndex.api_name == "Order",
            )
        )
        assert index is not None
        indexed_prop = next(
            item
            for item in index.config_json["properties"]
            if item["apiName"] == "status"
        )
        assert indexed_prop["_valueTypeConfig"]["apiName"] == "percent"
        assert indexed_prop["_valueTypeConfig"]["baseType"] == "double"


def test_publish_refreshes_indexes_and_audit(project_context: ProjectContext) -> None:
    pack = _load_pack()
    with _session() as session:
        service = OntologyService(session)
        draft = service.import_pack(
            project_context.project_id, pack, None, project_context.principal
        )

        assert draft.version == 1
        assert draft.revision == 1
        assert draft.status == "draft"

        result = service.publish(
            project_context.project_id,
            draft.revision,
            project_context.principal,
        )

        assert result.validation.ok
        assert result.published.status == "published"
        assert result.published.version == 1
        assert result.published.change_summary is not None
        assert result.published.change_summary["fromVersion"] is None
        assert result.published.change_summary["toVersion"] == 1
        assert result.draft.status == "draft"
        assert result.draft.version == 2
        assert result.draft.revision == 2
        assert result.draft.schema_json == pack
        assert result.diff.summary["added"] > 0
        published_id = result.published.id

    with _session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ObjectTypeIndex)
                .where(ObjectTypeIndex.version_id == published_id)
            )
            == 6
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(LinkTypeIndex)
                .where(LinkTypeIndex.version_id == published_id)
            )
            == 6
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(ActionTypeIndex)
                .where(ActionTypeIndex.version_id == published_id)
            )
            == 5
        )
        approve = session.scalar(
            select(ActionTypeIndex).where(
                ActionTypeIndex.version_id == published_id,
                ActionTypeIndex.api_name == "ApproveRefund",
            )
        )
        assert approve is not None
        assert approve.target_object_type == "Refund"

        event = session.scalar(
            select(AuditEvent).where(
                AuditEvent.project_id == project_context.project_id,
                AuditEvent.event_type == "schema.published",
            )
        )
        assert event is not None
        assert event.actor_type == "development"
        assert event.actor_id is None
        assert event.before is None
        assert event.after is not None
        assert event.after["version"] == 1
        assert event.event_metadata is not None
        assert event.event_metadata["toVersion"] == 1


def test_put_draft_rejects_stale_revision(project_context: ProjectContext) -> None:
    pack = _load_pack()
    with _session() as session:
        service = OntologyService(session)
        draft = service.import_pack(
            project_context.project_id, pack, None, project_context.principal
        )
        old_revision = draft.revision
        modified = copy.deepcopy(pack)
        modified["metadata"]["description"] = "updated in t4"

        updated = service.put_draft(
            project_context.project_id,
            modified,
            old_revision,
            project_context.principal,
        )

        assert updated.revision == old_revision + 1
        assert updated.schema_json["metadata"]["description"] == "updated in t4"

        with pytest.raises(RevisionConflict) as exc_info:
            service.put_draft(
                project_context.project_id,
                pack,
                old_revision,
                project_context.principal,
            )

        assert exc_info.value.code == "VERSION_CONFLICT"
        assert exc_info.value.details[0]["expectedRevision"] == old_revision
        assert exc_info.value.details[0]["actualRevision"] == updated.revision

        current = service.get_draft(project_context.project_id, project_context.principal)
        assert current.revision == updated.revision
        assert current.schema_json["metadata"]["description"] == "updated in t4"


def test_concurrent_publish_only_one_succeeds(project_context: ProjectContext) -> None:
    pack = _load_pack()
    with _session() as session:
        service = OntologyService(session)
        draft = service.import_pack(
            project_context.project_id, pack, None, project_context.principal
        )
        revision = draft.revision

    barrier = threading.Barrier(2)

    def attempt() -> tuple[str, Any]:
        with _session() as session:
            service = OntologyService(session)
            barrier.wait(timeout=10)
            try:
                result = service.publish(
                    project_context.project_id,
                    revision,
                    project_context.principal,
                )
            except RevisionConflict as exc:
                return ("conflict", exc)
            return ("published", result)

    with ThreadPoolExecutor(max_workers=2) as executor:
        futures = [executor.submit(attempt) for _ in range(2)]
        outcomes = [future.result(timeout=30) for future in futures]

    published = [outcome for outcome in outcomes if outcome[0] == "published"]
    conflicts = [outcome for outcome in outcomes if outcome[0] == "conflict"]
    assert len(published) == 1
    assert len(conflicts) == 1
    assert conflicts[0][1].code == "VERSION_CONFLICT"

    with _session() as session:
        versions = list(
            session.scalars(
                select(OntologyVersion)
                .where(OntologyVersion.project_id == project_context.project_id)
                .order_by(OntologyVersion.version)
            )
        )
        assert [(version.version, version.status) for version in versions] == [
            (1, "published"),
            (2, "draft"),
        ]
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.project_id == project_context.project_id,
                    AuditEvent.event_type == "schema.published",
                )
            )
            == 1
        )


def test_rollback_copies_version_and_can_publish(project_context: ProjectContext) -> None:
    pack = _load_pack()
    with _session() as session:
        service = OntologyService(session)
        draft = service.import_pack(
            project_context.project_id, pack, None, project_context.principal
        )
        first = service.publish(
            project_context.project_id,
            draft.revision,
            project_context.principal,
        )
        assert first.published.version == 1

        edited = copy.deepcopy(pack)
        edited["metadata"]["description"] = "version two"
        assert first.draft is not None
        service.put_draft(
            project_context.project_id,
            edited,
            first.draft.revision,
            project_context.principal,
        )
        current = service.get_draft(project_context.project_id, project_context.principal)
        second = service.publish(
            project_context.project_id,
            current.revision,
            project_context.principal,
        )
        assert second.published.version == 2
        assert second.draft.version == 3
        revision_before_rollback = second.draft.revision

        rolled_back = service.rollback(
            project_context.project_id,
            1,
            revision_before_rollback,
            project_context.principal,
        )
        assert rolled_back.version == 3
        assert rolled_back.status == "draft"
        assert rolled_back.revision == revision_before_rollback + 1
        assert rolled_back.schema_json == pack
        assert rolled_back.change_summary == {"rollbackFromVersion": 1}

        third = service.publish(
            project_context.project_id,
            rolled_back.revision,
            project_context.principal,
        )
        assert third.published.version == 3
        assert third.published.schema_json == pack
        assert third.draft.version == 4

    with _session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.project_id == project_context.project_id,
                    AuditEvent.event_type == "schema.rollback_started",
                )
            )
            == 1
        )


def test_invalid_publish_leaves_draft_unchanged(project_context: ProjectContext) -> None:
    pack = _load_pack()
    with _session() as session:
        service = OntologyService(session)
        draft = service.import_pack(
            project_context.project_id, pack, None, project_context.principal
        )
        invalid_pack = {
            "apiVersion": "odp/v1alpha1",
            "kind": "OntologyPack",
            "metadata": {},
            "spec": {},
        }
        stored = service.put_draft(
            project_context.project_id,
            invalid_pack,
            draft.revision,
            project_context.principal,
        )

        validation = service.validate_draft(
            project_context.project_id,
            project_context.principal,
        )
        assert not validation.ok
        assert validation.errors

        with pytest.raises(OntologyInvalid) as exc_info:
            service.publish(
                project_context.project_id,
                stored.revision,
                project_context.principal,
            )
        assert exc_info.value.code == "ONTOLOGY_INVALID"
        assert exc_info.value.validation.errors

        current = service.get_draft(project_context.project_id, project_context.principal)
        assert current.status == "draft"
        assert current.revision == stored.revision
        assert current.schema_json == invalid_pack

    with _session() as session:
        assert (
            session.scalar(
                select(func.count())
                .select_from(ObjectTypeIndex)
                .where(ObjectTypeIndex.version_id == current.id)
            )
            == 0
        )
        assert (
            session.scalar(
                select(func.count())
                .select_from(AuditEvent)
                .where(
                    AuditEvent.project_id == project_context.project_id,
                    AuditEvent.event_type == "schema.published",
                )
            )
            == 0
        )


def test_export_import_round_trip(project_context: ProjectContext) -> None:
    pack = _load_pack()
    with _session() as session:
        service = OntologyService(session)
        draft = service.import_pack(
            project_context.project_id, pack, None, project_context.principal
        )

        yaml_document = service.export_pack(
            project_context.project_id,
            project_context.principal,
            format="yaml",
        )
        parsed = yaml.safe_load(yaml_document)
        assert parsed == pack
        revision_before_import = draft.revision

        imported = service.import_pack(
            project_context.project_id,
            parsed,
            revision_before_import,
            project_context.principal,
        )
        assert imported.revision == revision_before_import + 1
        assert diff_packs(pack, imported.schema_json).is_empty

        json_document = service.export_pack(
            project_context.project_id,
            project_context.principal,
            format="json",
        )
        assert json.loads(json_document) == pack


def test_discard_then_import_creates_next_version(project_context: ProjectContext) -> None:
    pack = _load_pack()
    with _session() as session:
        service = OntologyService(session)
        draft = service.import_pack(
            project_context.project_id, pack, None, project_context.principal
        )
        first = service.publish(
            project_context.project_id,
            draft.revision,
            project_context.principal,
        )
        discarded_revision = first.draft.revision

        service.discard_draft(
            project_context.project_id,
            discarded_revision,
            project_context.principal,
        )
        with pytest.raises(DraftNotFound):
            service.get_draft(project_context.project_id, project_context.principal)

        reimported = service.import_pack(
            project_context.project_id,
            pack,
            None,
            project_context.principal,
        )
        assert reimported.version == 2
        assert reimported.revision == discarded_revision
        assert reimported.status == "draft"


def test_cross_tenant_project_is_hidden(project_context: ProjectContext) -> None:
    other_principal = Principal(
        subject="other-owner",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )
    with _session() as session:
        service = OntologyService(session)
        with pytest.raises(ProjectNotFound):
            service.get_draft(project_context.project_id, other_principal)


def test_install_template_idempotent_conflict_skip_and_replace(
    project_context: ProjectContext,
) -> None:
    pack = _load_pack()
    with _session() as session:
        service = OntologyService(session)
        installed = service.install_template(
            project_context.project_id,
            "retail-supply-chain",
            project_context.principal,
        )
        assert installed.changed is True
        assert installed.draft.version == 1
        assert installed.draft.revision == 1
        assert installed.draft.schema_json == pack
        assert installed.conflicts == ()
        assert installed.skipped == ()

        warning_codes = {warning.code for warning in installed.validation.warnings}
        assert "TEMPLATE_ROLE_UNBOUND" in warning_codes
        assert "TEMPLATE_GROUP_UNBOUND" in warning_codes
        assert "ACTION_TARGET_AMBIGUOUS" in warning_codes

        repeated = service.install_template(
            project_context.project_id,
            "retail-supply-chain",
            project_context.principal,
            expected_revision=installed.draft.revision,
        )
        assert repeated.changed is False
        assert repeated.draft.revision == installed.draft.revision
        assert service.validate_draft(project_context.project_id, project_context.principal).ok

        published = service.publish(
            project_context.project_id,
            repeated.draft.revision,
            project_context.principal,
        )
        assert published.published.version == 1
        assert published.draft.version == 2

        modified = copy.deepcopy(pack)
        modified["spec"]["objectTypes"][0]["displayName"] = "Project-specific order"
        current = service.put_draft(
            project_context.project_id,
            modified,
            published.draft.revision,
            project_context.principal,
        )
        current_revision = current.revision

        with pytest.raises(TemplateConflict) as exc_info:
            service.install_template(
                project_context.project_id,
                "retail-supply-chain",
                project_context.principal,
                expected_revision=current_revision,
            )
        assert exc_info.value.details == [{"collection": "objectTypes", "apiName": "Order"}]

        skipped = service.install_template(
            project_context.project_id,
            "retail-supply-chain",
            project_context.principal,
            expected_revision=current_revision,
            on_conflict="skip",
        )
        assert skipped.changed is False
        assert skipped.draft.revision == current_revision
        assert any(
            conflict.collection == "objectTypes" and conflict.api_name == "Order"
            for conflict in skipped.conflicts
        )
        assert skipped.skipped

        replaced = service.install_template(
            project_context.project_id,
            "retail-supply-chain",
            project_context.principal,
            expected_revision=current_revision,
            replace_existing=True,
        )
        assert replaced.changed is True
        assert replaced.replaced is True
        assert replaced.draft.schema_json == pack
        assert replaced.draft.revision == current_revision + 1


def test_install_and_publish_manufacturing_template(
    project_context: ProjectContext,
) -> None:
    with _session() as session:
        service = OntologyService(session)
        installed = service.install_template(
            project_context.project_id,
            "discrete-manufacturing",
            project_context.principal,
        )

        assert installed.changed is True
        assert installed.conflicts == ()
        assert installed.skipped == ()
        assert installed.validation.ok
        spec = installed.draft.schema_json["spec"]
        assert len(spec["objectTypes"]) == 35
        assert len(spec["linkTypes"]) == 48
        assert len(spec["actionTypes"]) == 27
        assert len(spec["queryTypes"]) == 4

        published = service.publish(
            project_context.project_id,
            installed.draft.revision,
            project_context.principal,
        )
        assert published.published.version == 1
        assert published.published.status == "published"
        assert len(published.published.schema_json["spec"]["objectTypes"]) == 35


def test_seed_installs_template_and_is_idempotent() -> None:
    _require_ontology_tables()
    suffix = uuid.uuid4().hex[:10]
    tenant_slug = f"seed-{suffix}"
    project_slug = "retail-supply-chain"
    tenant_id: uuid.UUID | None = None

    try:
        with _session() as session:
            first = seed_demo(
                session,
                tenant_slug=tenant_slug,
                tenant_name="Seed Test Tenant",
                project_slug=project_slug,
                project_name="Seed Test Project",
            )
        assert first.created_ontology is True
        assert first.ontology_version == 1
        assert first.template_warnings
        assert {warning.code for warning in first.template_warnings} >= {
            "TEMPLATE_ROLE_UNBOUND",
            "ACTION_TARGET_AMBIGUOUS",
        }

        with _session() as session:
            second = seed_demo(
                session,
                tenant_slug=tenant_slug,
                tenant_name="Seed Test Tenant",
                project_slug=project_slug,
                project_name="Seed Test Project",
            )
        assert second.created_ontology is False
        assert second.ontology_version == 1
        assert second.template_warnings == ()

        with _session() as session:
            tenant = session.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
            assert tenant is not None
            tenant_id = tenant.id
            versions = list(
                session.scalars(
                    select(OntologyVersion)
                    .where(OntologyVersion.tenant_id == tenant.id)
                    .order_by(OntologyVersion.version)
                )
            )
            assert [(version.version, version.status) for version in versions] == [
                (1, "published"),
                (2, "draft"),
            ]
            assert (
                session.scalar(
                    select(func.count())
                    .select_from(ObjectTypeIndex)
                    .where(ObjectTypeIndex.version_id == versions[0].id)
                )
                == 6
            )
    finally:
        if tenant_id is None:
            with _session() as session:
                tenant_id = session.scalar(select(Tenant.id).where(Tenant.slug == tenant_slug))
        if tenant_id is not None:
            _cleanup_tenant(tenant_id)
