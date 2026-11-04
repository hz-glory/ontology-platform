"""Add trigram index for free-text primary-key search.

Revision ID: 0014_object_search_indexes
Revises: 0013_object_sets
Create Date: 2026-11-04

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_object_search_indexes"
down_revision: str | None = "0013_object_sets"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    has_trgm = op.get_bind().scalar(
        sa.text("SELECT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'pg_trgm')")
    )
    if has_trgm:
        op.create_index(
            "ix_objects_primary_key_trgm",
            "objects",
            ["primary_key"],
            unique=False,
            postgresql_using="gin",
            postgresql_ops={"primary_key": "gin_trgm_ops"},
        )
    else:
        op.create_index(
            "ix_objects_primary_key_trgm",
            "objects",
            ["primary_key"],
            unique=False,
        )


def downgrade() -> None:
    op.drop_index("ix_objects_primary_key_trgm", table_name="objects")
