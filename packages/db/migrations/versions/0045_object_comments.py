"""Asynchronous object comments for Object Views and inline edit (D6).

Revision ID: 0045_object_comments
Revises: 0044_protocol_connectors
Create Date: 2026-12-15

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0045_object_comments"
down_revision: str | None = "0044_protocol_connectors"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "object_comments",
        sa.Column("id", UUID(as_uuid=True), nullable=False),
        sa.Column("tenant_id", UUID(as_uuid=True), nullable=False),
        sa.Column("project_id", UUID(as_uuid=True), nullable=False),
        sa.Column("object_id", UUID(as_uuid=True), nullable=False),
        sa.Column("object_type", sa.String(120), nullable=False),
        sa.Column("primary_key", sa.String(255), nullable=False),
        sa.Column("author_id", UUID(as_uuid=True), nullable=True),
        sa.Column("author_name", sa.String(255), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("mentions", JSONB(), nullable=False, server_default="[]"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["project_id"], ["projects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["object_id"], ["objects.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["author_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_object_comments_object",
        "object_comments",
        ["project_id", "object_type", "object_id", "created_at"],
    )
    op.create_index("ix_object_comments_tenant", "object_comments", ["tenant_id", "created_at"])
    op.create_index("ix_object_comments_tenant_id", "object_comments", ["tenant_id"])


def downgrade() -> None:
    op.drop_index("ix_object_comments_tenant_id", table_name="object_comments")
    op.drop_index("ix_object_comments_tenant", table_name="object_comments")
    op.drop_index("ix_object_comments_object", table_name="object_comments")
    op.drop_table("object_comments")
