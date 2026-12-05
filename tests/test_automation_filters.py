"""Pure condition-to-filter compilation for FDE automations (R3+)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from odp_db.automation_service import AutomationService


def test_composite_conditions_keep_every_predicate() -> None:
    service = AutomationService(None)  # type: ignore[arg-type]
    filters = service._filters(
        {
            "kind": "allOf",
            "conditions": [
                {"kind": "threshold", "property": "severity", "operator": "eq", "value": "critical"},
                {"kind": "filter", "filter": "defectId:eq:DEF-00001"},
                {"kind": "timeWindow", "notBefore": "00:00", "notAfter": "23:59"},
            ],
        },
        project_id=None,  # type: ignore[arg-type]
        automation_name="test",
    )
    assert filters is not None
    assert [(item.property, item.value) for item in filters] == [
        ("severity", "critical"),
        ("defectId", "DEF-00001"),
    ]


def test_gating_condition_without_predicate_is_met() -> None:
    service = AutomationService(None)  # type: ignore[arg-type]
    filters = service._filters(
        {"kind": "timeWindow", "notBefore": "00:00", "notAfter": "23:59"},
        project_id=None,  # type: ignore[arg-type]
        automation_name="test",
    )
    assert filters == []


def test_outside_time_window_is_not_met() -> None:
    service = AutomationService(None)  # type: ignore[arg-type]
    future = (datetime.now(UTC) + timedelta(minutes=5)).strftime("%H:%M")
    filters = service._filters(
        {"kind": "timeWindow", "notBefore": future},
        project_id=None,  # type: ignore[arg-type]
        automation_name="test",
    )
    assert filters is None
