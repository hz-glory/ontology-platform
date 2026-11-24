"""Agent budget guardrails and automatic model downgrade (P1-6c).

Budgets are optional per project. When a window's accumulated cost reaches the
configured limit, the agent either switches to a cheaper fallback model (with
an audit event and a turn notice) or refuses new calls with a stable error.

Revision ID: 0030_agent_model_budget
Revises: 0029_ontology_publish_proposals
Create Date: 2026-11-24

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0030_agent_model_budget"
down_revision: str | None = "0029_ontology_publish_proposals"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("project_model_configs", sa.Column("budget_usd", sa.Float(), nullable=True))
    op.add_column(
        "project_model_configs",
        sa.Column("budget_window_days", sa.Integer(), nullable=False, server_default="30"),
    )
    op.add_column("project_model_configs", sa.Column("degrade_model", sa.String(120), nullable=True))


def downgrade() -> None:
    op.drop_column("project_model_configs", "degrade_model")
    op.drop_column("project_model_configs", "budget_window_days")
    op.drop_column("project_model_configs", "budget_usd")
