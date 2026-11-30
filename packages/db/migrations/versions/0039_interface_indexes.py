"""Published interface index for interface object sets and implementer lookups.

Revision ID: 0039_interface_indexes
Revises: 0038_action_reverts
Create Date: 2026-11-30

"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision: str = "0039_interface_indexes"
down_revision: str | None = "0038_action_reverts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "interface_index",
        sa.Column("version_id", UUID(as_uuid=True), nullable=False),
        sa.Column("api_name", sa.String(100), nullable=False),
        sa.Column("config_json", JSONB(), nullable=False),
        sa.ForeignKeyConstraint(
            ["version_id"], ["ontology_versions.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("version_id", "api_name", name="pk_interface_index"),
    )
    op.create_index(
        "ix_interface_index_api_name", "interface_index", ["api_name"]
    )


def downgrade() -> None:
    op.drop_index("ix_interface_index_api_name", table_name="interface_index")
    op.drop_table("interface_index")
