"""Per-tenant audit retention with a guarded append-only trigger (P1-9c).

Normal clients still cannot update, delete, or truncate audit events. A
retention sweep sets the transaction-local ``odp.audit_prune`` flag before it
deletes rows older than the tenant's configured window, so pruning is explicit
and auditable instead of silently weakening append-only semantics.

Revision ID: 0034_audit_retention
Revises: 0033_export_jobs
Create Date: 2026-11-24

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import UUID

revision: str = "0034_audit_retention"
down_revision: str | None = "0033_export_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "audit_retention_policies",
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("retention_days", sa.Integer(), nullable=False, server_default="365"),
        sa.Column("legal_hold", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("updated_by", sa.String(255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("tenant_id"),
        sa.CheckConstraint(
            "retention_days >= 0 AND retention_days <= 3650",
            name="ck_audit_retention_days",
        ),
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION odp_audit_events_immutable()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            IF TG_OP = 'DELETE' AND current_setting('odp.audit_prune', true) = 'on' THEN
                RETURN OLD;
            END IF;
            RAISE EXCEPTION 'audit_events is append-only'
                USING ERRCODE = 'P0001';
        END;
        $$;
        """
    )


def downgrade() -> None:
    op.execute(
        """
        CREATE OR REPLACE FUNCTION odp_audit_events_immutable()
        RETURNS trigger
        LANGUAGE plpgsql
        AS $$
        BEGIN
            RAISE EXCEPTION 'audit_events is append-only'
                USING ERRCODE = 'P0001';
        END;
        $$;
        """
    )
    op.drop_table("audit_retention_policies")
