"""Trackable project and tenant export jobs (P1-9b).

An export job records who requested which scope, the worker-generated ZIP
artifact, and a small stats manifest so the UI can poll status and offer a
download without blocking the request.

Revision ID: 0033_export_jobs
Revises: 0032_saml_configs
Create Date: 2026-11-24

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0033_export_jobs"
down_revision: str | None = "0032_saml_configs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "export_jobs",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=True),
        sa.Column("scope", sa.String(16), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="queued"),
        sa.Column("requested_by", sa.String(255), nullable=False),
        sa.Column("artifact_name", sa.String(255), nullable=True),
        sa.Column("stats_json", JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.CheckConstraint("scope IN ('project', 'tenant')", name="ck_export_jobs_scope"),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'failed')",
            name="ck_export_jobs_status",
        ),
        sa.CheckConstraint(
            "(scope = 'tenant' AND project_id IS NULL) OR (scope = 'project' AND project_id IS NOT NULL)",
            name="ck_export_jobs_scope_project",
        ),
    )
    op.create_index("ix_export_jobs_tenant_created", "export_jobs", ["tenant_id", "created_at"])


def downgrade() -> None:
    op.drop_index("ix_export_jobs_tenant_created", table_name="export_jobs")
    op.drop_table("export_jobs")
