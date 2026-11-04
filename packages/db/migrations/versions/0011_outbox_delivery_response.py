"""Persist outbox delivery responses and durations.

Revision ID: 0011_outbox_delivery_response
Revises: 0010_action_compensation
Create Date: 2026-11-04

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0011_outbox_delivery_response"
down_revision: str | None = "0010_action_compensation"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "outbox_events",
        sa.Column(
            "delivery_response",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
        ),
    )
    op.add_column(
        "outbox_events",
        sa.Column("delivery_duration_ms", sa.Integer(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("outbox_events", "delivery_duration_ms")
    op.drop_column("outbox_events", "delivery_response")
