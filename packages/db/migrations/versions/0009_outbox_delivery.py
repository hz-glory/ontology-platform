"""Outbox delivery listing index.

Revision ID: 0009_outbox_delivery
Revises: 0008_dataset_quality
Create Date: 2026-11-02

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0009_outbox_delivery"
down_revision: str | None = "0008_dataset_quality"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_index(
        "ix_outbox_events_project_status_created",
        "outbox_events",
        ["project_id", "status", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_outbox_events_project_status_created", table_name="outbox_events")
