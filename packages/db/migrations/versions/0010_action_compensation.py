"""Action compensation linkage.

Revision ID: 0010_action_compensation
Revises: 0009_outbox_delivery
Create Date: 2026-11-03

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0010_action_compensation"
down_revision: str | None = "0009_outbox_delivery"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "action_executions",
        sa.Column(
            "compensates_execution_id",
            postgresql.UUID(as_uuid=True),
            nullable=True,
        ),
    )
    op.add_column(
        "action_executions",
        sa.Column("compensation_reason", sa.Text(), nullable=True),
    )
    op.create_foreign_key(
        "fk_action_executions_compensates",
        "action_executions",
        "action_executions",
        ["compensates_execution_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_action_executions_compensates",
        "action_executions",
        ["compensates_execution_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(
        "ix_action_executions_compensates",
        table_name="action_executions",
    )
    op.drop_constraint(
        "fk_action_executions_compensates",
        "action_executions",
        type_="foreignkey",
    )
    op.drop_column("action_executions", "compensation_reason")
    op.drop_column("action_executions", "compensates_execution_id")
