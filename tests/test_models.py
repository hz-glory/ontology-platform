from __future__ import annotations

from sqlalchemy.orm import configure_mappers

from odp_core.enums import ActorType, OntologyVersionStatus
from odp_db.base import Base
from odp_db.models import (
    ActionTypeIndex,
    AuditEvent,
    JobQueue,
    LinkTypeIndex,
    ObjectTypeIndex,
    OntologyVersion,
    Project,
    Tenant,
)

EXPECTED_TABLES = {
    "tenants",
    "projects",
    "job_queue",
    "ontology_versions",
    "object_types_index",
    "link_types_index",
    "action_types_index",
    "audit_events",
}


def test_tables_are_registered() -> None:
    assert set(Base.metadata.tables) >= EXPECTED_TABLES


def test_mappers_configure() -> None:
    configure_mappers()

    assert Tenant.projects.property.mapper.class_ is Project
    assert Project.tenant.property.mapper.class_ is Tenant
    assert Project.ontology_versions.property.mapper.class_ is OntologyVersion
    assert OntologyVersion.project.property.mapper.class_ is Project
    assert OntologyVersion.tenant.property.mapper.class_ is Tenant
    assert OntologyVersion.object_types.property.mapper.class_ is ObjectTypeIndex
    assert OntologyVersion.link_types.property.mapper.class_ is LinkTypeIndex
    assert OntologyVersion.action_types.property.mapper.class_ is ActionTypeIndex
    assert AuditEvent.tenant.property.mapper.class_ is Tenant
    assert JobQueue.__tablename__ == "job_queue"


def test_ontology_version_constraints_and_defaults() -> None:
    table = OntologyVersion.__table__
    constraint_names = {constraint.name for constraint in table.constraints if constraint.name}
    indexes = {index.name: index for index in table.indexes}

    assert {
        "ck_ontology_versions_version_positive",
        "ck_ontology_versions_revision_positive",
        "ck_ontology_versions_status",
        "uq_ontology_versions_project_version",
    } <= constraint_names
    assert table.c.status.server_default.arg == OntologyVersionStatus.DRAFT.value
    assert table.c.revision.server_default.arg == "1"

    draft_index = indexes["uq_ontology_versions_project_draft"]
    assert draft_index.unique is True
    assert str(draft_index.dialect_options["postgresql"]["where"]) == "status = 'draft'"
    assert "ix_ontology_versions_project_status" in indexes


def test_ontology_index_tables_use_composite_primary_keys() -> None:
    for model in (ObjectTypeIndex, LinkTypeIndex, ActionTypeIndex):
        assert {column.name for column in model.__table__.primary_key} == {
            "version_id",
            "api_name",
        }
        assert model.__table__.c.version_id.foreign_keys
        assert model.__table__.c.config_json.nullable is False

    assert ActionTypeIndex.__table__.c.target_object_type.nullable is True


def test_audit_event_shape_and_indexes() -> None:
    table = AuditEvent.__table__
    constraint_names = {constraint.name for constraint in table.constraints if constraint.name}
    index_names = {index.name for index in table.indexes}

    assert "ck_audit_events_actor_type" in constraint_names
    assert "project_id" not in {
        fk.parent.name for fk in table.foreign_keys
    }  # audit survives project deletion
    assert {
        "ix_audit_events_tenant_project_created",
        "ix_audit_events_tenant_created",
    } <= index_names
    assert AuditEvent.event_metadata.property.columns[0].name == "metadata"
    assert ActorType.DEVELOPMENT.value == "development"
