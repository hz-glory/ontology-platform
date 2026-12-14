"""Unit tests for the migration upgrade/rollback drill helpers."""

from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

import pytest  # noqa: E402
from ops.upgrade_drill import (  # noqa: E402
    Counts,
    DrillUnsafe,
    assert_drill_url_safe,
    build_report,
    counts_equal,
)


def test_drill_url_safety() -> None:
    source = "postgresql+psycopg://odp:odp@localhost:5432/odp"
    with pytest.raises(DrillUnsafe):
        assert_drill_url_safe(source, None)
    with pytest.raises(DrillUnsafe):
        assert_drill_url_safe(source, source)
    assert (
        assert_drill_url_safe(source, "postgresql+psycopg://odp:odp@localhost:5432/odp_drill")
        .endswith("odp_drill")
    )


def test_counts_equal_is_key_based() -> None:
    assert counts_equal({"tenants": 1, "objects": 5}, {"tenants": 1, "objects": 5, "x": 9})
    assert not counts_equal({"tenants": 1}, {"tenants": 2})


def test_build_report_gates(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ops.upgrade_drill.revision_of", lambda url: "0044_protocol_connectors")
    baseline = Counts(1, 1, 10, 1)
    args = dict(
        drill_url="postgresql+psycopg://odp:odp@localhost:5432/odp_drill",
        revision="0044_protocol_connectors",
        previous="0043_document_chunks",
        baseline=baseline,
        after_upgrade=baseline,
        after_rollback=baseline,
        after_second_rollback=baseline,
        after_reapply=baseline,
        upgrade_seconds=1.2,
        rollback_seconds=0.8,
        reapply_seconds=1.1,
    )
    report = build_report(**args)  # type: ignore[arg-type]
    assert report["status"] == "ok"
    assert all(report["checks"].values())

    lost = Counts(1, 1, 9, 1)
    failed = build_report(**{**args, "after_upgrade": lost})  # type: ignore[arg-type]
    assert failed["status"] == "failed"
    assert failed["checks"]["upgradePreservesData"] is False
