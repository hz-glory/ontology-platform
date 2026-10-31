"""Datasets, object/property/link mappings, and sync runs.

Revision ID: 0006_datasets_and_mappings
Revises: 0005_action_executions
Create Date: 2026-10-31

"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = '0006_datasets_and_mappings'
down_revision: str | None = '0005_action_executions'
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('connections',
    sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('project_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('type', sa.String(length=32), nullable=False),
    sa.Column('config_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('secret_ref', sa.String(length=255), nullable=True),
    sa.Column('status', sa.String(length=24), server_default='untested', nullable=False),
    sa.Column('last_tested_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_error', sa.String(length=2048), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("status IN ('untested', 'active', 'error', 'disabled')", name='ck_connections_status'),
    sa.CheckConstraint("type IN ('postgresql', 'rest', 'csv')", name='ck_connections_type'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'name', name='uq_connections_project_name')
    )
    op.create_index(op.f('ix_connections_project_id'), 'connections', ['project_id'], unique=False)
    op.create_index(op.f('ix_connections_tenant_id'), 'connections', ['tenant_id'], unique=False)
    op.create_index('ix_connections_tenant_project', 'connections', ['tenant_id', 'project_id'], unique=False)
    op.create_table('datasets',
    sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('project_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('connection_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('kind', sa.String(length=24), nullable=False),
    sa.Column('physical_ref', sa.String(length=512), nullable=False),
    sa.Column('config_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('status', sa.String(length=24), server_default='active', nullable=False),
    sa.Column('row_count', sa.Integer(), server_default='0', nullable=False),
    sa.Column('last_profiled_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_error', sa.String(length=2048), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("kind IN ('table', 'view', 'file', 'api')", name='ck_datasets_kind'),
    sa.CheckConstraint("status IN ('active', 'error', 'disabled')", name='ck_datasets_status'),
    sa.ForeignKeyConstraint(['connection_id'], ['connections.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'name', name='uq_datasets_project_name')
    )
    op.create_index('ix_datasets_project_connection', 'datasets', ['project_id', 'connection_id'], unique=False)
    op.create_index(op.f('ix_datasets_project_id'), 'datasets', ['project_id'], unique=False)
    op.create_index(op.f('ix_datasets_tenant_id'), 'datasets', ['tenant_id'], unique=False)
    op.create_table('dataset_columns',
    sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('dataset_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('data_type', sa.String(length=80), nullable=False),
    sa.Column('nullable', sa.Boolean(), nullable=False),
    sa.Column('ordinal', sa.Integer(), nullable=False),
    sa.Column('is_primary_key', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('sample_values', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.Column('classification', sa.String(length=80), nullable=True),
    sa.ForeignKeyConstraint(['dataset_id'], ['datasets.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('dataset_id', 'name', name='uq_dataset_columns_dataset_name')
    )
    op.create_index(op.f('ix_dataset_columns_dataset_id'), 'dataset_columns', ['dataset_id'], unique=False)
    op.create_table('object_mappings',
    sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('project_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('dataset_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('name', sa.String(length=160), nullable=False),
    sa.Column('object_type', sa.String(length=100), nullable=False),
    sa.Column('mode', sa.String(length=16), server_default='full', nullable=False),
    sa.Column('key_column', sa.String(length=160), nullable=False),
    sa.Column('watermark_column', sa.String(length=160), nullable=True),
    sa.Column('tombstone_column', sa.String(length=160), nullable=True),
    sa.Column('batch_size', sa.Integer(), server_default='1000', nullable=False),
    sa.Column('conflict_policy', sa.String(length=32), server_default='source_wins', nullable=False),
    sa.Column('last_watermark', sa.String(length=512), nullable=True),
    sa.Column('last_synced_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('last_run_id', postgresql.UUID(as_uuid=True), nullable=True),
    sa.Column('status', sa.String(length=24), server_default='active', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("mode IN ('full', 'incremental')", name='ck_object_mappings_mode'),
    sa.CheckConstraint("status IN ('active', 'invalid', 'disabled')", name='ck_object_mappings_status'),
    sa.ForeignKeyConstraint(['dataset_id'], ['datasets.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('project_id', 'object_type', name='uq_object_mappings_project_type')
    )
    op.create_index('ix_object_mappings_project_dataset', 'object_mappings', ['project_id', 'dataset_id'], unique=False)
    op.create_index(op.f('ix_object_mappings_project_id'), 'object_mappings', ['project_id'], unique=False)
    op.create_index(op.f('ix_object_mappings_tenant_id'), 'object_mappings', ['tenant_id'], unique=False)
    op.create_table('link_mappings',
    sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('mapping_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('link_type', sa.String(length=100), nullable=False),
    sa.Column('from_property', sa.String(length=100), nullable=False),
    sa.Column('to_property', sa.String(length=100), nullable=True),
    sa.ForeignKeyConstraint(['mapping_id'], ['object_mappings.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('mapping_id', 'link_type', name='uq_link_mappings_link_type')
    )
    op.create_index(op.f('ix_link_mappings_mapping_id'), 'link_mappings', ['mapping_id'], unique=False)
    op.create_table('property_mappings',
    sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('mapping_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('property_name', sa.String(length=100), nullable=False),
    sa.Column('column_name', sa.String(length=160), nullable=True),
    sa.Column('expression', sa.String(length=1024), nullable=True),
    sa.Column('transform_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('default_value', postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    sa.ForeignKeyConstraint(['mapping_id'], ['object_mappings.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('mapping_id', 'property_name', name='uq_property_mappings_property')
    )
    op.create_index(op.f('ix_property_mappings_mapping_id'), 'property_mappings', ['mapping_id'], unique=False)
    op.create_table('sync_runs',
    sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('project_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('mapping_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('mode', sa.String(length=16), nullable=False),
    sa.Column('status', sa.String(length=24), server_default='running', nullable=False),
    sa.Column('watermark_before', sa.String(length=512), nullable=True),
    sa.Column('watermark_after', sa.String(length=512), nullable=True),
    sa.Column('stats_json', postgresql.JSONB(astext_type=sa.Text()), nullable=False),
    sa.Column('error', sa.String(length=2048), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
    sa.CheckConstraint("mode IN ('full', 'incremental')", name='ck_sync_runs_mode'),
    sa.CheckConstraint("status IN ('running', 'succeeded', 'partial', 'failed')", name='ck_sync_runs_status'),
    sa.ForeignKeyConstraint(['mapping_id'], ['object_mappings.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_sync_runs_mapping_started', 'sync_runs', ['mapping_id', 'started_at'], unique=False)
    op.create_index(op.f('ix_sync_runs_project_id'), 'sync_runs', ['project_id'], unique=False)
    op.create_index('ix_sync_runs_project_status', 'sync_runs', ['project_id', 'status'], unique=False)
    op.create_index(op.f('ix_sync_runs_tenant_id'), 'sync_runs', ['tenant_id'], unique=False)
    op.create_table('sync_errors',
    sa.Column('id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('project_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('run_id', postgresql.UUID(as_uuid=True), nullable=False),
    sa.Column('row_number', sa.Integer(), nullable=False),
    sa.Column('primary_key', sa.String(length=255), nullable=True),
    sa.Column('column_name', sa.String(length=160), nullable=True),
    sa.Column('property_name', sa.String(length=100), nullable=True),
    sa.Column('code', sa.String(length=80), nullable=False),
    sa.Column('message', sa.String(length=1024), nullable=False),
    sa.Column('raw_value', sa.String(length=4096), nullable=True),
    sa.ForeignKeyConstraint(['project_id'], ['projects.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['run_id'], ['sync_runs.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.create_index('ix_sync_errors_run', 'sync_errors', ['run_id', 'row_number'], unique=False)


def downgrade() -> None:
    op.drop_index('ix_sync_errors_run', table_name='sync_errors')
    op.drop_table('sync_errors')
    op.drop_index(op.f('ix_sync_runs_tenant_id'), table_name='sync_runs')
    op.drop_index('ix_sync_runs_project_status', table_name='sync_runs')
    op.drop_index(op.f('ix_sync_runs_project_id'), table_name='sync_runs')
    op.drop_index('ix_sync_runs_mapping_started', table_name='sync_runs')
    op.drop_table('sync_runs')
    op.drop_index(op.f('ix_property_mappings_mapping_id'), table_name='property_mappings')
    op.drop_table('property_mappings')
    op.drop_index(op.f('ix_link_mappings_mapping_id'), table_name='link_mappings')
    op.drop_table('link_mappings')
    op.drop_index(op.f('ix_object_mappings_tenant_id'), table_name='object_mappings')
    op.drop_index(op.f('ix_object_mappings_project_id'), table_name='object_mappings')
    op.drop_index('ix_object_mappings_project_dataset', table_name='object_mappings')
    op.drop_table('object_mappings')
    op.drop_index(op.f('ix_dataset_columns_dataset_id'), table_name='dataset_columns')
    op.drop_table('dataset_columns')
    op.drop_index(op.f('ix_datasets_tenant_id'), table_name='datasets')
    op.drop_index(op.f('ix_datasets_project_id'), table_name='datasets')
    op.drop_index('ix_datasets_project_connection', table_name='datasets')
    op.drop_table('datasets')
    op.drop_index('ix_connections_tenant_project', table_name='connections')
    op.drop_index(op.f('ix_connections_tenant_id'), table_name='connections')
    op.drop_index(op.f('ix_connections_project_id'), table_name='connections')
    op.drop_table('connections')
