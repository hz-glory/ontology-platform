from __future__ import annotations

from typing import Any

from sqlalchemy.orm import configure_mappers

from odp_core.enums import ActorType, OntologyVersionStatus
from odp_db.base import Base
from odp_db.models import (
    ActionTypeIndex,
    AuditEvent,
    AuthSession,
    AuthToken,
    Group,
    GroupMember,
    IdempotencyKey,
    Invitation,
    JobQueue,
    LinkTypeIndex,
    Membership,
    ObjectLink,
    ObjectRecord,
    ObjectTypeIndex,
    OntologyVersion,
    OutboxEvent,
    Project,
    Tenant,
    User,
    UserIdentity,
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
    "objects",
    "object_links",
    "idempotency_keys",
    "outbox_events",
    "users",
    "user_identities",
    "sessions",
    "auth_tokens",
    "invitations",
    "memberships",
    "groups",
    "group_members",
    "login_attempts",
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

    # D9/E4-T1 tenancy & auth model relations
    assert User.memberships.property.mapper.class_ is Membership
    assert User.identities.property.mapper.class_ is UserIdentity
    assert UserIdentity.user.property.mapper.class_ is User
    assert AuthSession.user.property.mapper.class_ is User
    assert AuthToken.user.property.mapper.class_ is User
    assert Invitation.tenant.property.mapper.class_ is Tenant
    assert Membership.user.property.mapper.class_ is User
    assert Membership.tenant.property.mapper.class_ is Tenant
    assert Group.members.property.mapper.class_ is GroupMember
    assert GroupMember.group.property.mapper.class_ is Group
    assert GroupMember.user.property.mapper.class_ is User


def test_auth_tenancy_table_shapes() -> None:
    def indexes_of(table: Any) -> set[str]:
        return {index.name for index in table.indexes}

    users = User.__table__
    user_email_index = next(iter(users.indexes))
    assert user_email_index.name == "ix_users_email"
    assert user_email_index.unique
    assert users.c.status.server_default.arg == "pending_verification"

    sessions = AuthSession.__table__
    assert "ix_sessions_refresh_token_hash" in indexes_of(sessions)
    assert {fk.ondelete for fk in sessions.foreign_keys if fk.parent.name == "tenant_id"} == {
        "CASCADE"
    }

    memberships = Membership.__table__
    assert "uq_memberships_tenant_user" in {
        constraint.name for constraint in memberships.constraints if constraint.name
    }
    assert "ck_memberships_role" in {
        constraint.name for constraint in memberships.constraints if constraint.name
    }

    groups = Group.__table__
    assert "uq_groups_tenant_name" in {
        constraint.name for constraint in groups.constraints if constraint.name
    }

    tokens = AuthToken.__table__
    assert "ix_auth_tokens_token_hash" in indexes_of(tokens)
    assert Tenant.__table__.c.timezone.server_default.arg == "UTC"
    assert Project.__table__.c.template_source.nullable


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


def test_object_tables_shape_and_indexes() -> None:
    objects = ObjectRecord.__table__
    constraint_names = {constraint.name for constraint in objects.constraints if constraint.name}
    indexes = {index.name: index for index in objects.indexes}

    assert "ck_objects_revision_positive" in constraint_names
    assert objects.c.revision.server_default.arg == "1"
    assert objects.c.deleted_at.nullable is True
    active_key = indexes["uq_objects_active_primary_key"]
    assert active_key.unique is True
    assert str(active_key.dialect_options["postgresql"]["where"]) == "deleted_at IS NULL"
    assert indexes["ix_objects_data_gin"].dialect_options["postgresql"]["using"] == "gin"
    assert (
        indexes["ix_objects_title_trgm"].dialect_options["postgresql"]["ops"]["title"]
        == "gin_trgm_ops"
    )

    links = ObjectLink.__table__
    link_constraints = {constraint.name for constraint in links.constraints if constraint.name}
    link_indexes = {index.name for index in links.indexes}
    assert "uq_object_links_edge" in link_constraints
    assert {"ix_object_links_from", "ix_object_links_to"} <= link_indexes
    assert {fk.parent.name for fk in links.foreign_keys} == {
        "tenant_id",
        "project_id",
        "from_object_id",
        "to_object_id",
    }

    idempotency = IdempotencyKey.__table__
    assert "uq_idempotency_keys_scope" in {
        constraint.name for constraint in idempotency.constraints if constraint.name
    }
    assert IdempotencyKey.request_hash.type.length == 64

    outbox = OutboxEvent.__table__
    assert "uq_outbox_events_idempotency" in {
        constraint.name for constraint in outbox.constraints if constraint.name
    }
    assert outbox.c.status.server_default.arg == "pending"
