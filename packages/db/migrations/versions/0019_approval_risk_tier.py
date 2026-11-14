"""Approval risk tier snapshot (approval inbox UI).

Revision ID: 0019_approval_risk_tier
Revises: 0018_oidc_login_codes
Create Date: 2026-11-14

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0019_approval_risk_tier"
down_revision: str | None = "0018_oidc_login_codes"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "action_approvals",
        sa.Column("risk_tier", sa.String(length=24), nullable=True),
    )
    # Backfill from the execution's action_config governance snapshot so existing
    # pending approvals surface the same risk tier the self-approval guard uses.
    op.execute(
        "UPDATE action_approvals AS a SET risk_tier = e.action_config -> 'governance' ->> 'riskTier' "
        "FROM action_executions AS e WHERE a.execution_id = e.id"
    )


def downgrade() -> None:
    op.drop_column("action_approvals", "risk_tier")
