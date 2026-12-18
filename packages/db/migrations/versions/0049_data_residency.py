"""Tenant data residency configuration (stage C).

Revision ID: 0049_data_residency
Revises: 0048_tenant_domains
Create Date: 2026-12-18

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0049_data_residency"
down_revision: str | None = "0048_tenant_domains"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("tenants", sa.Column("data_region", sa.String(64), nullable=True))
    op.add_column(
        "tenants",
        sa.Column(
            "residency_override",
            sa.Boolean(),
            nullable=False,
            server_default=sa.false(),
        ),
    )


def downgrade() -> None:
    op.drop_column("tenants", "residency_override")
    op.drop_column("tenants", "data_region")
