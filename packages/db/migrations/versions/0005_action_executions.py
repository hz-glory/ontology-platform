"""Action executions, approval snapshots, and approval votes.

Revision ID: 0005_action_executions
Revises: 0004_csv_imports
Create Date: 2026-10-29

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_action_executions"
down_revision: str | None = "0004_csv_imports"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "action_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("action_type", sa.String(length=160), nullable=False),
        sa.Column("action_version", sa.Integer(), nullable=False),
        sa.Column(
            "action_config",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
        ),
        sa.Column("status", sa.String(length=32), server_default="pending", nullable=False),
        sa.Column("idempotency_key", sa.String(length=255), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("target_object_type", sa.String(length=100), nullable=True),
        sa.Column("target_object_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("target_primary_key", sa.String(length=255), nullable=True),
        sa.Column("actor_type", sa.String(length=32), nullable=False),
        sa.Column("actor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("actor_subject", sa.String(length=255), nullable=False),
        sa.Column(
            "input",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("result", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("error", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column(
            "audit_event_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ("
            "'pending', 'running', 'succeeded', 'failed', "
            "'pending_approval', 'approved', 'rejected', 'cancelled'"
            ")",
            name="ck_action_executions_status",
        ),
        sa.CheckConstraint(
            "action_version >= 1",
            name="ck_action_executions_version_positive",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["target_object_id"], ["objects.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id",
            "project_id",
            "action_type",
            "idempotency_key",
            name="uq_action_executions_idempotency",
        ),
    )
    op.create_index("ix_action_executions_tenant_id", "action_executions", ["tenant_id"])
    op.create_index("ix_action_executions_project_id", "action_executions", ["project_id"])
    op.create_index(
        "ix_action_executions_tenant_project_created",
        "action_executions",
        ["tenant_id", "project_id", "created_at"],
    )
    op.create_index(
        "ix_action_executions_project_type_status",
        "action_executions",
        ["project_id", "action_type", "status"],
    )

    op.create_table(
        "action_approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("execution_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("status", sa.String(length=24), server_default="pending", nullable=False),
        sa.Column(
            "required_roles",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column(
            "required_groups",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("quorum", sa.Integer(), server_default="1", nullable=False),
        sa.Column("approval_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("timeout", sa.String(length=32), nullable=True),
        sa.Column("requested_by_subject", sa.String(length=255), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'cancelled')",
            name="ck_action_approvals_status",
        ),
        sa.CheckConstraint("quorum >= 1", name="ck_action_approvals_quorum_positive"),
        sa.CheckConstraint(
            "approval_count >= 0",
            name="ck_action_approvals_count_non_negative",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["execution_id"],
            ["action_executions.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("execution_id", name="uq_action_approvals_execution"),
    )
    op.create_index("ix_action_approvals_tenant_id", "action_approvals", ["tenant_id"])
    op.create_index("ix_action_approvals_project_id", "action_approvals", ["project_id"])
    op.create_index(
        "ix_action_approvals_tenant_project_status",
        "action_approvals",
        ["tenant_id", "project_id", "status"],
    )

    op.create_table(
        "action_approval_votes",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("voter_actor_type", sa.String(length=32), nullable=False),
        sa.Column("voter_actor_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("voter_subject", sa.String(length=255), nullable=False),
        sa.Column("decision", sa.String(length=16), nullable=False),
        sa.Column("comment", sa.String(length=2048), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "decision IN ('approve', 'reject')",
            name="ck_action_approval_votes_decision",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["approval_id"],
            ["action_approvals.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "approval_id",
            "voter_subject",
            name="uq_action_approval_votes_voter",
        ),
    )
    op.create_index(
        "ix_action_approval_votes_approval",
        "action_approval_votes",
        ["approval_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_action_approval_votes_approval", table_name="action_approval_votes")
    op.drop_table("action_approval_votes")

    op.drop_index(
        "ix_action_approvals_tenant_project_status",
        table_name="action_approvals",
    )
    op.drop_index("ix_action_approvals_project_id", table_name="action_approvals")
    op.drop_index("ix_action_approvals_tenant_id", table_name="action_approvals")
    op.drop_table("action_approvals")

    op.drop_index(
        "ix_action_executions_project_type_status",
        table_name="action_executions",
    )
    op.drop_index(
        "ix_action_executions_tenant_project_created",
        table_name="action_executions",
    )
    op.drop_index("ix_action_executions_project_id", table_name="action_executions")
    op.drop_index("ix_action_executions_tenant_id", table_name="action_executions")
    op.drop_table("action_executions")
