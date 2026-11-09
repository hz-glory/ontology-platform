"""Unit tests for the demo failure-scenario helpers (no database access)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "demo_scenarios.py"


def _load_demo_scenarios() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo_scenarios", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


scenarios = _load_demo_scenarios()


# -- sync fault --------------------------------------------------------------


def test_target_base_path_appends_marker() -> None:
    assert scenarios.target_base_path("/data/demo/mes") == (
        "/data/demo/mes/__demo_source_offline__"
    )
    assert scenarios.target_base_path("/data/demo/mes/") == (
        "/data/demo/mes/__demo_source_offline__"
    )


def test_break_base_path_copies_and_points_at_dead_path() -> None:
    original = {"basePath": "/data/demo/mes", "testPath": "work_center.csv"}
    broken = scenarios.break_base_path(original)
    assert broken["basePath"] == "/data/demo/mes/__demo_source_offline__"
    assert broken["testPath"] == "work_center.csv"
    # The original config is not mutated.
    assert original["basePath"] == "/data/demo/mes"


def test_break_base_path_rejects_missing_or_rebroken_config() -> None:
    import pytest

    with pytest.raises(ValueError):
        scenarios.break_base_path({"delimiter": ","})
    with pytest.raises(ValueError):
        scenarios.break_base_path({"basePath": "/data/__demo_source_offline__"})


def test_restore_base_path_roundtrip_and_identity() -> None:
    broken = {"basePath": "/data/demo/mes/__demo_source_offline__"}
    restored = scenarios.restore_base_path(broken)
    assert restored == {"basePath": "/data/demo/mes"}
    # Roundtrip: breaking a restored config yields the same broken config.
    assert scenarios.break_base_path(restored) == broken  # type: ignore[arg-type]
    clean = {"basePath": "/data/demo/mes"}
    assert scenarios.restore_base_path(clean) is None


def test_is_broken_config_ignores_non_marker_paths() -> None:
    assert scenarios.is_broken_config({"basePath": "/x/__demo_source_offline__"}) is True
    assert scenarios.is_broken_config({"basePath": "/x/mes"}) is False
    assert scenarios.is_broken_config({}) is False


# -- writeback fault ---------------------------------------------------------


def test_offline_table_name_matches_seed_table() -> None:
    assert scenarios.WRITEBACK_TABLE == "erp_production_order_release"
    assert (
        scenarios.offline_table_name(scenarios.WRITEBACK_TABLE)
        == "erp_production_order_release__demo_offline"
    )


def test_writeback_rename_statement_quotes_identifiers() -> None:
    statement = scenarios.writeback_rename_statement("writeback", "erp_release", "moved")
    assert statement == 'ALTER TABLE "writeback"."erp_release" RENAME TO "moved"'


def test_scenario_constants_reference_demo_pages() -> None:
    assert scenarios.INTEGRATIONS_PAGE.startswith("/w/acme/p/manufacturing-demo/")
    assert scenarios.TENANT_SLUG == "acme"
    assert scenarios.PROJECT_SLUG == "manufacturing-demo"
