"""Approval SLA reminders and escalation (P1-1b).

The approval row remembers when the current stage was reminded and escalated so
the worker can emit each notice once per stage. Both markers reset when the
approval advances to a new stage, giving every level its own SLA timeline.

Revision ID: 0027_approval_sla_notices
Revises: 0026_approval_stages
Create Date: 2026-11-22

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0027_approval_sla_notices"
down_revision: str | None = "0026_approval_stages"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "action_approvals",
        sa.Column("stage_reminded_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "action_approvals",
        sa.Column("stage_escalated_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("action_approvals", "stage_escalated_at")
    op.drop_column("action_approvals", "stage_reminded_at")
