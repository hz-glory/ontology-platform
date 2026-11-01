"""Dataset column quality metrics.

Revision ID: 0008_dataset_quality
Revises: 0007_sync_scheduling
Create Date: 2026-11-01

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = '0008_dataset_quality'
down_revision: str | None = '0007_sync_scheduling'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'dataset_columns',
        sa.Column('null_count', sa.Integer(), server_default='0', nullable=False),
    )
    op.add_column(
        'dataset_columns',
        sa.Column('distinct_count', sa.Integer(), server_default='0', nullable=False),
    )


def downgrade() -> None:
    op.drop_column('dataset_columns', 'distinct_count')
    op.drop_column('dataset_columns', 'null_count')
