"""Governed external agent gateway clients (E6).

Revision ID: 0051_agent_gateway
Revises: 0050_ontology_feedback
Create Date: 2026-12-19

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0051_agent_gateway"
down_revision: str | None = "0050_ontology_feedback"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "agent_gateway_clients",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(160), nullable=False),
        sa.Column("secret_hash", sa.String(64), nullable=False),
        sa.Column("allowed_tools", JSONB(), nullable=False, server_default="[]"),
        sa.Column("status", sa.String(16), nullable=False, server_default="active"),
        sa.Column("created_by", sa.String(255), nullable=False),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "name", name="uq_agent_gateway_project_name"),
    )
    op.create_index("ix_agent_gateway_project", "agent_gateway_clients", ["project_id", "status"])
    op.create_index("ix_agent_gateway_clients_tenant_id", "agent_gateway_clients", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_agent_gateway_clients_tenant_id", table_name="agent_gateway_clients")
    op.drop_index("ix_agent_gateway_project", table_name="agent_gateway_clients")
    op.drop_table("agent_gateway_clients")
