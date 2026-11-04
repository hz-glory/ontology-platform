"""Add saved object sets.

Revision ID: 0013_object_sets
Revises: 0012_query_views
Create Date: 2026-11-04

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0013_object_sets"
down_revision: str | None = "0012_query_views"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "object_sets",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("api_name", sa.String(length=100), nullable=False),
        sa.Column("display_name", sa.String(length=255), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("object_type", sa.String(length=100), nullable=False),
        sa.Column(
            "definition",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("created_by", sa.String(length=255), nullable=True),
        sa.Column("updated_by", sa.String(length=255), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("revision >= 1", name="ck_object_sets_revision_positive"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "api_name", name="uq_object_sets_project_api_name"),
    )
    op.create_index(
        op.f("ix_object_sets_project_id"),
        "object_sets",
        ["project_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_object_sets_tenant_id"),
        "object_sets",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        "ix_object_sets_project_object_type",
        "object_sets",
        ["project_id", "object_type"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_object_sets_project_object_type", table_name="object_sets")
    op.drop_index(op.f("ix_object_sets_tenant_id"), table_name="object_sets")
    op.drop_index(op.f("ix_object_sets_project_id"), table_name="object_sets")
    op.drop_table("object_sets")
