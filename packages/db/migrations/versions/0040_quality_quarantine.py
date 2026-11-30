"""Quarantine store for records rejected by quality write gates.

Revision ID: 0040_quality_quarantine
Revises: 0039_interface_indexes
Create Date: 2026-11-30

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0040_quality_quarantine"
down_revision: str | None = "0039_interface_indexes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "quality_quarantine",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=False),
        sa.Column("object_type", sa.String(100), nullable=False),
        sa.Column("primary_key", sa.String(255), nullable=True),
        sa.Column("data", JSONB(), nullable=False),
        sa.Column("violations", JSONB(), nullable=False),
        sa.Column("source", sa.String(32), nullable=False),
        sa.Column(
            "status",
            sa.String(16),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("created_by", sa.String(255), nullable=False),
        sa.Column("resolution_note", sa.Text(), nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column(
            "resolved_at", sa.DateTime(timezone=True), nullable=True
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'resolved', 'discarded')",
            name="ck_quality_quarantine_status",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_quality_quarantine_project_status",
        "quality_quarantine",
        ["project_id", "status"],
    )


def downgrade() -> None:
    op.drop_index("ix_quality_quarantine_project_status", table_name="quality_quarantine")
    op.drop_table("quality_quarantine")
