"""Ontology branches for FDE-led draft collaboration and delta merge.

Revision ID: 0037_ontology_branches
Revises: 0036_object_attachments
Create Date: 2026-11-29

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0037_ontology_branches"
down_revision: str | None = "0036_object_attachments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ontology_branches",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("slug", sa.String(100), nullable=False),
        sa.Column("base_version", sa.Integer(), nullable=False),
        sa.Column("schema_json", JSONB(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "status",
            sa.String(16),
            nullable=False,
            server_default="active",
        ),
        sa.Column("created_by", sa.String(255), nullable=False),
        sa.Column("updated_by", sa.String(255), nullable=False),
        sa.Column("merged_version", sa.Integer(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.CheckConstraint(
            "status IN ('active', 'merged', 'discarded')",
            name="ck_ontology_branches_status",
        ),
        sa.CheckConstraint("base_version >= 1", name="ck_ontology_branches_base_version"),
        sa.CheckConstraint("revision >= 1", name="ck_ontology_branches_revision"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("project_id", "slug", name="uq_ontology_branches_project_slug"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ontology_branches_project_status",
        "ontology_branches",
        ["project_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_ontology_branches_project_status", table_name="ontology_branches")
    op.drop_table("ontology_branches")
