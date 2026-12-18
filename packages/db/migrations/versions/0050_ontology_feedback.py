"""Agent feedback on governed ontology knowledge pages (E1).

Revision ID: 0050_ontology_feedback
Revises: 0049_data_residency
Create Date: 2026-12-19

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0050_ontology_feedback"
down_revision: str | None = "0049_data_residency"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ontology_feedback",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=False),
        sa.Column("page_api_name", sa.String(160), nullable=False),
        sa.Column("useful", sa.Boolean(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("actor", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_ontology_feedback_project_page",
        "ontology_feedback",
        ["project_id", "page_api_name", "created_at"],
    )
    op.create_index("ix_ontology_feedback_tenant_id", "ontology_feedback", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_ontology_feedback_tenant_id", table_name="ontology_feedback")
    op.drop_index("ix_ontology_feedback_project_page", table_name="ontology_feedback")
    op.drop_table("ontology_feedback")
