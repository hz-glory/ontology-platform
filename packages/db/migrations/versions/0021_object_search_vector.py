"""Add objects.search_vector (tsvector) with GIN index and backfill.

Word-level search vector maintained at write time by the object services.
The text is segmented as alphanumeric words plus overlapping CJK bigrams so
`to_tsvector('simple')` can serve Chinese substring/multi-word search without
a segmentation extension (§9.56).

The backfill runs entirely in SQL: the searchable property names per object
type are computed in Python (shared-type resolution), then one server-side
UPDATE segments the text with the same rules as the Python write path —
ASCII/digit runs stay whole, CJK runs become overlapping bigrams.

Revision ID: 0021_object_search_vector
Revises: 0020_api_keys
Create Date: 2026-11-16

"""

from __future__ import annotations

import json
from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import TSVECTOR

revision: str = "0021_object_search_vector"
down_revision: str | None = "0020_api_keys"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TEXT_TYPE_NAMES = frozenset({"string", "duration", "enum", "objectRef"})

# Mirrors the Python segmentation in odp_db.object_service._segment_search_text:
# lowercase first, then split into ASCII word runs and CJK runs; CJK runs are
# replaced by overlapping two-character bigrams (a single CJK character is
# kept as-is so one-character queries keep matching).
_BACKFILL_SQL = """
WITH props AS (
    SELECT x.version_id, x."apiName", x.names
    FROM jsonb_to_recordset(CAST(:types AS jsonb))
        AS x(version_id uuid, "apiName" text, names text[])
),
src AS (
    SELECT o.id,
           lower(
               coalesce(o.title, '') || ' ' || coalesce(o.primary_key, '') || ' ' ||
               coalesce((
                   SELECT string_agg(o.data ->> n, ' ')
                   FROM unnest(p.names) AS n
                   WHERE o.data ->> n IS NOT NULL
               ), '')
           ) AS txt
    FROM objects o
    JOIN projects pr ON pr.id = o.project_id
    JOIN ontology_versions ov ON ov.project_id = pr.id AND ov.status = 'published'
    JOIN props p ON p.version_id = ov.id AND p."apiName" = o.object_type
    WHERE o.deleted_at IS NULL AND o.search_vector IS NULL
),
runs AS (
    SELECT id, (regexp_matches(txt, '[a-z0-9]+|[\\u3400-\\u9fff\\uf900-\\ufaff]+', 'g'))[1] AS run
    FROM src
),
tokens AS (
    SELECT id,
           CASE
               WHEN run ~ '[\\u3400-\\u9fff]' AND length(run) > 1 THEN
                   (SELECT string_agg(substring(run, i, 2), ' ')
                    FROM generate_series(1, length(run) - 1) AS i)
               ELSE run
           END AS toks
    FROM runs
),
seg AS (
    SELECT src.id, string_agg(t.toks, ' ') AS text
    FROM src
    LEFT JOIN tokens t ON t.id = src.id
    GROUP BY src.id
)
UPDATE objects o
SET search_vector = to_tsvector('simple', coalesce(s.text, ''))
FROM seg s
WHERE o.id = s.id
"""


def _resolve_shared(data_type: dict | None, shared_types: dict | None, depth: int = 0) -> dict:
    if depth > 20 or not isinstance(data_type, dict):
        return {}
    if data_type.get("type") != "shared":
        return data_type
    shared = (
        shared_types.get(data_type.get("sharedPropertyType"))
        if isinstance(shared_types, dict)
        else None
    )
    shared_type = shared.get("dataType") if isinstance(shared, dict) else None
    return _resolve_shared(shared_type, shared_types, depth + 1)


def _searchable_names(config: dict, shared_types: dict) -> list[str]:
    names: list[str] = []
    for item in config.get("properties") or []:
        if not isinstance(item, dict):
            continue
        if isinstance(item.get("derived"), dict) or item.get("sensitive") is True:
            continue
        projections = item.get("projections")
        if isinstance(projections, dict) and projections.get("search") is False:
            continue
        resolved = _resolve_shared(item.get("dataType"), shared_types)
        if resolved.get("type") in _TEXT_TYPE_NAMES:
            names.append(item["apiName"])
    return names


def upgrade() -> None:
    op.add_column("objects", sa.Column("search_vector", TSVECTOR, nullable=True))
    op.create_index(
        "ix_objects_search_vector",
        "objects",
        ["search_vector"],
        unique=False,
        postgresql_using="gin",
    )
    _backfill()


def _backfill() -> None:
    """Populate search_vector for existing non-deleted objects in one SQL pass."""

    bind = op.get_bind()
    type_rows = bind.execute(
        sa.text(
            """
            SELECT ov.id AS version_id, oti.api_name,
                   oti.config_json AS config, ov.schema_json
            FROM ontology_versions ov
            JOIN object_types_index oti ON oti.version_id = ov.id
            WHERE ov.status = 'published'
            """
        )
    ).fetchall()
    entries = []
    for row in type_rows:
        spec = (row.schema_json or {}).get("spec") or {}
        shared = {
            item["apiName"]: item
            for item in (spec.get("sharedPropertyTypes") or [])
            if isinstance(item, dict) and isinstance(item.get("apiName"), str)
        }
        entries.append(
            {
                "version_id": str(row.version_id),
                "apiName": row.api_name,
                "names": _searchable_names(row.config, shared),
            }
        )
    bind.execute(sa.text(_BACKFILL_SQL), {"types": json.dumps(entries)})


def downgrade() -> None:
    op.drop_index("ix_objects_search_vector", table_name="objects")
    op.drop_column("objects", "search_vector")
