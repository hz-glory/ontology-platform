"""Persisted agent eval experiments with baselines and comparison.

Revision ID: 0042_agent_eval_experiments
Revises: 0041_agent_thread_lifecycle
Create Date: 2026-11-30

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0042_agent_eval_experiments"
down_revision: str | None = "0041_agent_thread_lifecycle"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_eval_experiments",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("suite", sa.String(120), nullable=False),
        sa.Column("ontology_version", sa.Integer(), nullable=True),
        sa.Column("model_config", JSONB(), nullable=False),
        sa.Column("status", sa.String(16), server_default="succeeded", nullable=False),
        sa.Column("summary", JSONB(), nullable=False),
        sa.Column("results", JSONB(), nullable=False),
        sa.Column("baseline_id", UUID(as_uuid=True), nullable=True),
        sa.Column("created_by", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('running', 'succeeded', 'failed')",
            name="ck_agent_eval_experiments_status",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["baseline_id"], ["agent_eval_experiments.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_agent_eval_experiments_project_created",
        "agent_eval_experiments",
        ["project_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_eval_experiments_project_created", table_name="agent_eval_experiments")
    op.drop_table("agent_eval_experiments")
