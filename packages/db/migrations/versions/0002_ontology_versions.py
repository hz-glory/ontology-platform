"""Ontology versions, published query indexes, and append-only audit events.

Revision ID: 0002_ontology_versions
Revises: 0001_initial
Create Date: 2026-10-26

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_ontology_versions"
down_revision: str | None = "0001_initial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ontology_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("status", sa.String(length=32), server_default="draft", nullable=False),
        sa.Column(
            "schema_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column(
            "change_summary",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint("version >= 1", name="ck_ontology_versions_version_positive"),
        sa.CheckConstraint("revision >= 1", name="ck_ontology_versions_revision_positive"),
        sa.CheckConstraint(
            "status IN ('draft', 'published', 'archived')",
            name="ck_ontology_versions_status",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "version", name="uq_ontology_versions_project_version"),
    )
    op.create_index(
        "ix_ontology_versions_tenant_id", "ontology_versions", ["tenant_id"], unique=False
    )
    op.create_index(
        "ix_ontology_versions_project_id", "ontology_versions", ["project_id"], unique=False
    )
    op.create_index(
        "ix_ontology_versions_project_status",
        "ontology_versions",
        ["project_id", "status"],
        unique=False,
    )
    op.create_index(
        "uq_ontology_versions_project_draft",
        "ontology_versions",
        ["project_id"],
        unique=True,
        postgresql_where=sa.text("status = 'draft'"),
    )

    op.create_table(
        "object_types_index",
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("api_name", sa.String(length=100), nullable=False),
        sa.Column("primary_key", sa.String(length=100), nullable=False),
        sa.Column("title_key", sa.String(length=100), nullable=False),
        sa.Column(
            "config_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["version_id"], ["ontology_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("version_id", "api_name", name="pk_object_types_index"),
    )

    op.create_table(
        "link_types_index",
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("api_name", sa.String(length=100), nullable=False),
        sa.Column("from_type", sa.String(length=100), nullable=False),
        sa.Column("to_type", sa.String(length=100), nullable=False),
        sa.Column("cardinality", sa.String(length=32), nullable=False),
        sa.Column(
            "config_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["version_id"], ["ontology_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("version_id", "api_name", name="pk_link_types_index"),
    )

    op.create_table(
        "action_types_index",
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("api_name", sa.String(length=100), nullable=False),
        sa.Column("target_object_type", sa.String(length=100), nullable=True),
        sa.Column(
            "config_json",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["version_id"], ["ontology_versions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("version_id", "api_name", name="pk_action_types_index"),
    )

    op.create_table(
        "audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_type", sa.String(length=32), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("event_type", sa.String(length=80), nullable=False),
        sa.Column("resource_type", sa.String(length=80), nullable=False),
        sa.Column("resource_id", sa.String(length=255), nullable=True),
        sa.Column("before", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("after", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("ip", sa.String(length=64), nullable=True),
        sa.Column("user_agent", sa.String(length=512), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "actor_type IN ('user', 'api_key', 'fde_support', 'system', 'development')",
            name="ck_audit_events_actor_type",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_audit_events_tenant_project_created",
        "audit_events",
        ["tenant_id", "project_id", "created_at"],
        unique=False,
    )
    op.create_index(
        "ix_audit_events_tenant_created",
        "audit_events",
        ["tenant_id", "created_at"],
        unique=False,
    )

    op.execute(
        """
        CREATE FUNCTION odp_audit_events_immutable()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only'
                USING ERRCODE = 'P0001';
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_events_no_update
        BEFORE UPDATE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION odp_audit_events_immutable();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_events_no_delete
        BEFORE DELETE ON audit_events
        FOR EACH ROW EXECUTE FUNCTION odp_audit_events_immutable();
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_audit_events_no_truncate
        BEFORE TRUNCATE ON audit_events
        FOR EACH STATEMENT EXECUTE FUNCTION odp_audit_events_immutable();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_audit_events_no_truncate ON audit_events")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_events_no_delete ON audit_events")
    op.execute("DROP TRIGGER IF EXISTS trg_audit_events_no_update ON audit_events")
    op.execute("DROP FUNCTION IF EXISTS odp_audit_events_immutable()")

    op.drop_index("ix_audit_events_tenant_created", table_name="audit_events")
    op.drop_index("ix_audit_events_tenant_project_created", table_name="audit_events")
    op.drop_table("audit_events")

    op.drop_table("action_types_index")
    op.drop_table("link_types_index")
    op.drop_table("object_types_index")

    op.drop_index("uq_ontology_versions_project_draft", table_name="ontology_versions")
    op.drop_index("ix_ontology_versions_project_status", table_name="ontology_versions")
    op.drop_index("ix_ontology_versions_project_id", table_name="ontology_versions")
    op.drop_index("ix_ontology_versions_tenant_id", table_name="ontology_versions")
    op.drop_table("ontology_versions")
