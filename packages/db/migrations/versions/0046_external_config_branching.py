"""External app/pipeline config assets and their branch snapshots (D10).

Revision ID: 0046_external_config_branching
Revises: 0045_object_comments
Create Date: 2026-12-16

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0046_external_config_branching"
down_revision: str | None = "0045_object_comments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "external_configs",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("slug", sa.String(160), nullable=False),
        sa.Column("config_json", JSONB(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_by", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.CheckConstraint("kind IN ('app', 'pipeline')", name="ck_external_configs_kind"),
        sa.CheckConstraint("revision >= 1", name="ck_external_configs_revision"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("project_id", "kind", "slug", name="uq_external_configs_project"),
    )
    op.create_index("ix_external_configs_project", "external_configs", ["project_id", "kind"])
    op.create_index("ix_external_configs_tenant_id", "external_configs", ["tenant_id"])
    op.add_column(
        "ontology_branches",
        sa.Column(
            "base_external_configs_json",
            JSONB(),
            nullable=False,
            server_default="{}",
        ),
    )
    op.add_column(
        "ontology_branches",
        sa.Column(
            "external_configs_json",
            JSONB(),
            nullable=False,
            server_default="{}",
        ),
    )


def downgrade() -> None:
    op.drop_column("ontology_branches", "external_configs_json")
    op.drop_column("ontology_branches", "base_external_configs_json")
    op.drop_index("ix_external_configs_tenant_id", table_name="external_configs")
    op.drop_index("ix_external_configs_project", table_name="external_configs")
    op.drop_table("external_configs")
