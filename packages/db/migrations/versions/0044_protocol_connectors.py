"""Allow generic JDBC/OData connection types.

Revision ID: 0044_protocol_connectors
Revises: 0043_document_chunks
Create Date: 2026-12-14

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0044_protocol_connectors"
down_revision: str | None = "0043_document_chunks"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_constraint("ck_connections_type", "connections", type_="check")
    op.create_check_constraint(
        "ck_connections_type",
        "connections",
        "type IN ('postgresql', 'rest', 'csv', 'jdbc', 'odata')",
    )


def downgrade() -> None:
    op.execute("DELETE FROM connections WHERE type IN ('jdbc', 'odata')")
    op.drop_constraint("ck_connections_type", "connections", type_="check")
    op.create_check_constraint(
        "ck_connections_type",
        "connections",
        "type IN ('postgresql', 'rest', 'csv')",
    )
