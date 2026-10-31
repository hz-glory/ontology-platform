"""Sync scheduling, run trigger metadata, and retry linkage.

Revision ID: 0007_sync_scheduling
Revises: 0006_datasets_and_mappings
Create Date: 2026-10-31

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0007_sync_scheduling'
down_revision: str | None = '0006_datasets_and_mappings'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        'object_mappings',
        sa.Column('schedule', sa.String(length=16), server_default='manual', nullable=False),
    )
    op.add_column(
        'object_mappings',
        sa.Column(
            'schedule_enabled',
            sa.Boolean(),
            server_default=sa.text('false'),
            nullable=False,
        ),
    )
    op.add_column(
        'object_mappings',
        sa.Column('next_run_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        'object_mappings',
        sa.Column('last_scheduled_at', sa.DateTime(timezone=True), nullable=True),
    )
    op.create_check_constraint(
        'ck_object_mappings_schedule',
        'object_mappings',
        "schedule IN ('manual', 'hourly', 'daily')",
    )
    op.create_index(
        'ix_object_mappings_due',
        'object_mappings',
        ['schedule_enabled', 'next_run_at'],
        unique=False,
    )

    op.add_column(
        'sync_runs',
        sa.Column('trigger_type', sa.String(length=16), server_default='manual', nullable=False),
    )
    op.add_column(
        'sync_runs',
        sa.Column('attempt', sa.Integer(), server_default='1', nullable=False),
    )
    op.add_column(
        'sync_runs',
        sa.Column('retry_of', postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.add_column(
        'sync_runs',
        sa.Column('job_id', postgresql.UUID(as_uuid=True), nullable=True),
    )
    op.create_check_constraint(
        'ck_sync_runs_trigger_type',
        'sync_runs',
        "trigger_type IN ('manual', 'scheduled', 'retry')",
    )
    op.create_index('ix_sync_runs_job', 'sync_runs', ['job_id'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_sync_runs_job', table_name='sync_runs')
    op.drop_constraint('ck_sync_runs_trigger_type', 'sync_runs', type_='check')
    op.drop_column('sync_runs', 'job_id')
    op.drop_column('sync_runs', 'retry_of')
    op.drop_column('sync_runs', 'attempt')
    op.drop_column('sync_runs', 'trigger_type')

    op.drop_index('ix_object_mappings_due', table_name='object_mappings')
    op.drop_constraint('ck_object_mappings_schedule', 'object_mappings', type_='check')
    op.drop_column('object_mappings', 'last_scheduled_at')
    op.drop_column('object_mappings', 'next_run_at')
    op.drop_column('object_mappings', 'schedule_enabled')
    op.drop_column('object_mappings', 'schedule')
