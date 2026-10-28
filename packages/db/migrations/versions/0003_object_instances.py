"""Object instances, relationship instances, idempotency records, and outbox events.

Revision ID: 0003_object_instances
Revises: 0002_ontology_versions
Create Date: 2026-10-28

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_object_instances"
down_revision: str | None = "0002_ontology_versions"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # pg_trgm ships with standard PostgreSQL contrib, but some minimal local
    # PostgreSQL bundles omit it. Fall back to a btree index so migrations stay
    # portable; production images still get the trigram index.
    op.execute(
        """
        DO $$
        BEGIN
            BEGIN
                CREATE EXTENSION IF NOT EXISTS pg_trgm;
            EXCEPTION WHEN OTHERS THEN
                RAISE NOTICE 'pg_trgm unavailable; using btree title index';
            END;
        END;
        $$;
        """
    )

    op.create_table(
        "objects",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("object_type", sa.String(length=100), nullable=False),
        sa.Column("primary_key", sa.String(length=255), nullable=False),
        sa.Column("title", sa.String(length=512), nullable=False),
        sa.Column("data", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.CheckConstraint("revision >= 1", name="ck_objects_revision_positive"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_objects_tenant_id", "objects", ["tenant_id"], unique=False)
    op.create_index("ix_objects_project_id", "objects", ["project_id"], unique=False)
    op.create_index(
        "ix_objects_tenant_project_type",
        "objects",
        ["tenant_id", "project_id", "object_type"],
        unique=False,
    )
    op.create_index(
        "ix_objects_project_type_updated",
        "objects",
        ["project_id", "object_type", "updated_at"],
        unique=False,
    )
    op.create_index(
        "uq_objects_active_primary_key",
        "objects",
        ["project_id", "object_type", "primary_key"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )
    op.create_index(
        "ix_objects_data_gin",
        "objects",
        ["data"],
        unique=False,
        postgresql_using="gin",
    )
    has_trgm = op.get_bind().scalar(
        sa.text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm')")
    )
    if has_trgm:
        op.create_index(
            "ix_objects_title_trgm",
            "objects",
            ["title"],
            unique=False,
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        )
    else:
        op.create_index("ix_objects_title_trgm", "objects", ["title"], unique=False)

    op.create_table(
        "object_links",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("link_type", sa.String(length=100), nullable=False),
        sa.Column("from_object_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("to_object_id", postgresql.UUID(as_uuid=True), nullable=False),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["from_object_id"], ["objects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["to_object_id"], ["objects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_id",
            "link_type",
            "from_object_id",
            "to_object_id",
            name="uq_object_links_edge",
        ),
    )
    op.create_index(
        "ix_object_links_from",
        "object_links",
        ["tenant_id", "project_id", "link_type", "from_object_id"],
        unique=False,
    )
    op.create_index(
        "ix_object_links_to",
        "object_links",
        ["tenant_id", "project_id", "link_type", "to_object_id"],
        unique=False,
    )

    op.create_table(
        "idempotency_keys",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action_type", sa.String(length=160), nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response_json", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("resource_id", sa.String(length=255), nullable=True),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "project_id",
            "action_type",
            "idempotency_key",
            name="uq_idempotency_keys_scope",
        ),
    )

    op.create_table(
        "outbox_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("topic", sa.String(length=120), nullable=False),
        sa.Column("payload", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column(
            "available_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(length=255), nullable=True),
        sa.Column("last_error", sa.String(length=2048), nullable=True),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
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
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "project_id",
            "idempotency_key",
            name="uq_outbox_events_idempotency",
        ),
    )
    op.create_index(
        "ix_outbox_events_pending",
        "outbox_events",
        ["status", "available_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_outbox_events_pending", table_name="outbox_events")
    op.drop_table("outbox_events")

    op.drop_table("idempotency_keys")

    op.drop_index("ix_object_links_to", table_name="object_links")
    op.drop_index("ix_object_links_from", table_name="object_links")
    op.drop_table("object_links")

    op.drop_index("ix_objects_title_trgm", table_name="objects")
    op.drop_index("ix_objects_data_gin", table_name="objects")
    op.drop_index("uq_objects_active_primary_key", table_name="objects")
    op.drop_index("ix_objects_project_type_updated", table_name="objects")
    op.drop_index("ix_objects_tenant_project_type", table_name="objects")
    op.drop_index("ix_objects_project_id", table_name="objects")
    op.drop_index("ix_objects_tenant_id", table_name="objects")
    op.drop_table("objects")
