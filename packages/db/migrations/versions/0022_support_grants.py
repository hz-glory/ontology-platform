"""FDE support grants (PRD §5.14).

support_grants holds the time-boxed grant (scopes, expiry, revocation);
memberships.grant_id ties the grant's viewer membership to the grant;
audit_events.grant_id marks every operation performed under a grant.

Revision ID: 0022_support_grants
Revises: 0021_object_search_vector
Create Date: 2026-11-17

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0022_support_grants"
down_revision: str | None = "0021_object_search_vector"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "support_grants",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "tenant_id",
            UUID(as_uuid=True),
            sa.ForeignKey("tenants.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "project_id",
            UUID(as_uuid=True),
            sa.ForeignKey("projects.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("scopes", JSONB, nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status",
            sa.String(length=24),
            nullable=False,
            server_default="active",
        ),
        sa.Column(
            "created_by",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "revoked_by",
            UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "status IN ('active', 'revoked', 'expired')",
            name="ck_support_grants_status",
        ),
    )
    op.create_index(
        "ix_support_grants_tenant_id", "support_grants", ["tenant_id"], unique=False
    )
    op.create_index(
        "ix_support_grants_project_id", "support_grants", ["project_id"], unique=False
    )
    op.create_index(
        "ix_support_grants_tenant_status", "support_grants", ["tenant_id", "status"]
    )
    op.create_index(
        "ix_support_grants_user_status", "support_grants", ["user_id", "status"]
    )

    op.add_column(
        "memberships",
        sa.Column(
            "grant_id",
            UUID(as_uuid=True),
            sa.ForeignKey("support_grants.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "audit_events",
        sa.Column("grant_id", UUID(as_uuid=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("audit_events", "grant_id")
    op.drop_column("memberships", "grant_id")
    op.drop_index("ix_support_grants_user_status", table_name="support_grants")
    op.drop_index("ix_support_grants_tenant_status", table_name="support_grants")
    op.drop_index("ix_support_grants_project_id", table_name="support_grants")
    op.drop_index("ix_support_grants_tenant_id", table_name="support_grants")
    op.drop_table("support_grants")
