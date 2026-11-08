"""Enable pgvector and per-object semantic embeddings for RAG search.

Revision ID: 0016_semantic_search
Revises: 0015_model_gateway_and_agent
Create Date: 2026-11-07

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0016_semantic_search"
down_revision: str | None = "0015_model_gateway_and_agent"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")

    op.create_table(
        "object_embeddings",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("object_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("object_type", sa.String(length=100), nullable=False),
        sa.Column("primary_key", sa.String(length=255), nullable=False),
        sa.Column("provider", sa.String(length=32), nullable=False),
        sa.Column("model", sa.String(length=120), nullable=False),
        sa.Column("dimensions", sa.Integer(), nullable=False, server_default="384"),
        sa.Column("source_text", sa.Text(), nullable=False),
        sa.Column("embedding", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "dimensions >= 1",
            name="ck_object_embeddings_dimensions_positive",
        ),
        sa.ForeignKeyConstraint(["object_id"], ["objects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "project_id",
            "object_type",
            "primary_key",
            "provider",
            "model",
            name="uq_object_embeddings_object_model",
        ),
    )
    op.create_index(
        "ix_object_embeddings_project_type",
        "object_embeddings",
        ["project_id", "object_type"],
        unique=False,
    )
    op.create_index(
        "ix_object_embeddings_project_model",
        "object_embeddings",
        ["project_id", "provider", "model", "dimensions"],
        unique=False,
    )
    op.create_index(
        op.f("ix_object_embeddings_tenant_id"),
        "object_embeddings",
        ["tenant_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_object_embeddings_project_id"),
        "object_embeddings",
        ["project_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_object_embeddings_project_id"), table_name="object_embeddings")
    op.drop_index(op.f("ix_object_embeddings_tenant_id"), table_name="object_embeddings")
    op.drop_index(
        "ix_object_embeddings_project_model",
        table_name="object_embeddings",
    )
    op.drop_index(
        "ix_object_embeddings_project_type",
        table_name="object_embeddings",
    )
    op.drop_table("object_embeddings")
    # The vector extension intentionally stays installed on downgrade; other
    # databases may already depend on it.
