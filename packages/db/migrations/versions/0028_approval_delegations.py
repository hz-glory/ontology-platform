"""Approval delegations (P1-1c).

Tenant members with operator+ roles may nominate another active member to
decide approvals on their behalf for a bounded time window. Delegation rows are
revocable and votes record the original approver they stand in for.

Revision ID: 0028_approval_delegations
Revises: 0027_approval_sla_notices
Create Date: 2026-11-23

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0028_approval_delegations"
down_revision: str | None = "0027_approval_sla_notices"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "approval_delegations",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("from_user_id", UUID(as_uuid=True), nullable=False),
        sa.Column("to_user_id", UUID(as_uuid=True), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("from_user_id <> to_user_id", name="ck_approval_delegations_not_self"),
        sa.CheckConstraint("ends_at > starts_at", name="ck_approval_delegations_window"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["from_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["to_user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_approval_delegations_tenant_from",
        "approval_delegations",
        ["tenant_id", "from_user_id"],
    )
    op.create_index(
        "ix_approval_delegations_tenant_to",
        "approval_delegations",
        ["tenant_id", "to_user_id"],
    )
    op.add_column(
        "action_approval_votes",
        sa.Column("delegated_from_subject", sa.String(255), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("action_approval_votes", "delegated_from_subject")
    op.drop_index("ix_approval_delegations_tenant_to", table_name="approval_delegations")
    op.drop_index("ix_approval_delegations_tenant_from", table_name="approval_delegations")
    op.drop_table("approval_delegations")
