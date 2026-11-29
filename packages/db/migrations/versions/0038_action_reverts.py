"""Link action executions to their general revert execution.

Revision ID: 0038_action_reverts
Revises: 0037_ontology_branches
Create Date: 2026-11-29

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0038_action_reverts"
down_revision: str | None = "0037_ontology_branches"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "action_executions",
        sa.Column("reverts_execution_id", UUID(as_uuid=True), nullable=True),
    )
    op.create_foreign_key(
        "fk_action_executions_reverts",
        "action_executions",
        "action_executions",
        ["reverts_execution_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(
        "ix_action_executions_reverts",
        "action_executions",
        ["reverts_execution_id"],
    )


def downgrade() -> None:
    op.drop_index("ix_action_executions_reverts", table_name="action_executions")
    op.drop_constraint(
        "fk_action_executions_reverts", "action_executions", type_="foreignkey"
    )
    op.drop_column("action_executions", "reverts_execution_id")
