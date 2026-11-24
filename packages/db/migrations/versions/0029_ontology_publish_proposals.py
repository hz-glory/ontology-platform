"""FDE publish proposals (P1-5).

An FDE with draft-write access submits an immutable snapshot of the current
draft plus its change summary. A tenant manager approves (publishing that exact
snapshot) or rejects the proposal; the decision is recorded in the audit log.

Revision ID: 0029_ontology_publish_proposals
Revises: 0028_approval_delegations
Create Date: 2026-11-24

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0029_ontology_publish_proposals"
down_revision: str | None = "0028_approval_delegations"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ontology_publish_proposals",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=False),
        sa.Column("draft_revision", sa.Integer(), nullable=False),
        sa.Column("snapshot", JSONB, nullable=False),
        sa.Column("change_summary", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("submitted_by", sa.String(255), nullable=False),
        sa.Column("submitted_by_actor_type", sa.String(32), nullable=False),
        sa.Column("grant_id", UUID(as_uuid=True), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("published_version", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending', 'approved', 'rejected')",
            name="ck_ontology_publish_proposals_status",
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["grant_id"], ["support_grants.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ontology_publish_proposals_project_status",
        "ontology_publish_proposals",
        ["project_id", "status"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_ontology_publish_proposals_project_status",
        table_name="ontology_publish_proposals",
    )
    op.drop_table("ontology_publish_proposals")
