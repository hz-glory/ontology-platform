"""Resolve schema and example-pack assets in source and container layouts."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path

SCHEMA_DIR_ENV = "ODP_SCHEMA_DIR"
PACK_SCHEMA_FILENAME = "odp-ontology-pack.schema.json"


@lru_cache(maxsize=1)
def schema_root() -> Path:
    """Return the directory containing the ontology schemas and examples."""

    override = os.environ.get(SCHEMA_DIR_ENV)
    if override:
        root = Path(override)
        if root.is_file():
            root = root.parent
        if not root.is_dir():
            raise FileNotFoundError(f"{SCHEMA_DIR_ENV}={override!r} is not a schema directory")
        return root.resolve()

    for parent in Path(__file__).resolve().parents:
        candidate = parent / "schema"
        if (candidate / PACK_SCHEMA_FILENAME).is_file():
            return candidate.resolve()

    raise FileNotFoundError(
        f"cannot find the schema directory; set {SCHEMA_DIR_ENV} to its location"
    )


@lru_cache(maxsize=1)
def pack_schema_path() -> Path:
    return schema_root() / PACK_SCHEMA_FILENAME


def example_pack_path(filename: str) -> Path:
    """Return one example pack under ``schema/examples``."""

    path = schema_root() / "examples" / filename
    if not path.is_file():
        raise FileNotFoundError(f"cannot find ontology example pack: {path}")
    return path
