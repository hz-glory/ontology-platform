"""Agent thread lifecycle: status, archive time and run history visibility.

Revision ID: 0041_agent_thread_lifecycle
Revises: 0040_quality_quarantine
Create Date: 2026-11-30

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0041_agent_thread_lifecycle"
down_revision: str | None = "0040_quality_quarantine"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "agent_threads",
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
    )
    op.add_column(
        "agent_threads",
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_agent_threads_status",
        "agent_threads",
        "status IN ('active', 'archived')",
    )
    op.create_index(
        "ix_agent_threads_project_status",
        "agent_threads",
        ["project_id", "status", "updated_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_agent_threads_project_status", table_name="agent_threads")
    op.drop_constraint("ck_agent_threads_status", "agent_threads", type_="check")
    op.drop_column("agent_threads", "archived_at")
    op.drop_column("agent_threads", "status")
