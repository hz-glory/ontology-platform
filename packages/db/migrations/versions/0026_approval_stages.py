"""Serial multi-stage approvals (P1-1a).

An approval can now declare an ordered list of stages. The approval row keeps
the snapshot of all stages, the current stage index, and when the current stage
started so per-stage timeouts reset on advance. Votes record the stage they were
cast in; the unique constraint becomes stage-scoped so the same person may
decide different levels (while still being limited to one vote per level).

Revision ID: 0026_approval_stages
Revises: 0025_user_mfa
Create Date: 2026-11-22

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0026_approval_stages"
down_revision: str | None = "0025_user_mfa"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "action_approvals",
        sa.Column(
            "stages",
            JSONB,
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "action_approvals",
        sa.Column(
            "required_users",
            JSONB,
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
    )
    op.add_column(
        "action_approvals",
        sa.Column("current_stage", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "action_approvals",
        sa.Column("stage_started_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        "ck_action_approvals_current_stage_non_negative",
        "action_approvals",
        "current_stage >= 0",
    )
    op.add_column(
        "action_approval_votes",
        sa.Column("stage_index", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_check_constraint(
        "ck_action_approval_votes_stage_non_negative",
        "action_approval_votes",
        "stage_index >= 0",
    )
    op.drop_constraint(
        "uq_action_approval_votes_voter",
        "action_approval_votes",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_action_approval_votes_stage_voter",
        "action_approval_votes",
        ["approval_id", "stage_index", "voter_subject"],
    )


def downgrade() -> None:
    op.drop_constraint(
        "uq_action_approval_votes_stage_voter",
        "action_approval_votes",
        type_="unique",
    )
    op.create_unique_constraint(
        "uq_action_approval_votes_voter",
        "action_approval_votes",
        ["approval_id", "voter_subject"],
    )
    op.drop_constraint(
        "ck_action_approval_votes_stage_non_negative",
        "action_approval_votes",
        type_="check",
    )
    op.drop_column("action_approval_votes", "stage_index")
    op.drop_constraint(
        "ck_action_approvals_current_stage_non_negative",
        "action_approvals",
        type_="check",
    )
    op.drop_column("action_approvals", "stage_started_at")
    op.drop_column("action_approvals", "current_stage")
    op.drop_column("action_approvals", "required_users")
    op.drop_column("action_approvals", "stages")
