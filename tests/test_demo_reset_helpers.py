"""Unit tests for the demo reset helpers (no database access)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "demo_reset.py"


def _load_demo_reset() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo_reset", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


demo_reset = _load_demo_reset()


def test_build_truncate_statement_excludes_alembic_version() -> None:
    statement = demo_reset.build_truncate_statement(
        ["objects", "alembic_version", "agent_threads"], frozenset({"alembic_version"})
    )
    assert statement == 'TRUNCATE TABLE "agent_threads", "objects" RESTART IDENTITY CASCADE'


def test_build_truncate_statement_is_deterministic_and_sorted() -> None:
    first = demo_reset.build_truncate_statement(["b", "a", "c"], frozenset())
    second = demo_reset.build_truncate_statement(["c", "b", "a"], frozenset())
    assert first == second
    assert first == 'TRUNCATE TABLE "a", "b", "c" RESTART IDENTITY CASCADE'


def test_build_truncate_statement_empty_input_returns_none() -> None:
    statement = demo_reset.build_truncate_statement(
        ["alembic_version"], frozenset({"alembic_version"})
    )
    assert statement is None


def test_reindex_types_match_demo_contract() -> None:
    assert set(demo_reset.REINDEX_TYPES) == {"Defect", "PurchaseOrder"}


def test_snapshot_usable_requires_revision_match() -> None:
    meta = {"alembicRevision": "0016_semantic_search"}
    assert demo_reset.snapshot_usable(meta, "0016_semantic_search") is True
    assert demo_reset.snapshot_usable(meta, "0017_other") is False
    assert demo_reset.snapshot_usable(None, "0016_semantic_search") is False
    assert demo_reset.snapshot_usable(meta, None) is False


def test_snapshot_usable_requires_full_meta() -> None:
    assert demo_reset.snapshot_usable({}, "0016_semantic_search") is False
    assert demo_reset.snapshot_usable({"alembicRevision": None}, None) is False
