"""Add project-scoped views used by the Query Type runtime.

Revision ID: 0012_query_views
Revises: 0011_outbox_delivery_response
Create Date: 2026-11-04

"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "0012_query_views"
down_revision: str | None = "0011_outbox_delivery_response"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute(
        """
        CREATE VIEW query_objects AS
        SELECT
            id,
            tenant_id,
            project_id,
            object_type,
            primary_key,
            title,
            data,
            revision,
            created_at,
            updated_at
        FROM objects
        WHERE deleted_at IS NULL
          AND project_id = NULLIF(current_setting('odp.project_id', true), '')::uuid
        """
    )
    op.execute(
        """
        CREATE VIEW query_object_links AS
        SELECT
            id,
            tenant_id,
            project_id,
            link_type,
            from_object_id,
            to_object_id,
            created_at,
            updated_at
        FROM object_links
        WHERE project_id = NULLIF(current_setting('odp.project_id', true), '')::uuid
        """
    )


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS query_object_links")
    op.execute("DROP VIEW IF EXISTS query_objects")
