"""Unit tests for the D8 rehearsal driver pure helpers (no services needed)."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "demo_rehearsal.py"


def _load_demo_rehearsal() -> ModuleType:
    spec = importlib.util.spec_from_file_location("demo_rehearsal", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


driver = _load_demo_rehearsal()


def test_valid_copilot_frame_order_accepts_the_expected_sequence() -> None:
    assert driver.valid_copilot_frame_order(
        ["run_started", "step_started", "tool_result", "citations"]
        + ["step_started", "assistant_message", "run_completed"]
    )


def test_valid_copilot_frame_order_rejects_failures_and_gaps() -> None:
    assert not driver.valid_copilot_frame_order([])
    # missing the closing frame
    assert not driver.valid_copilot_frame_order(["run_started", "tool_result", "citations"])
    # a wrong opening frame
    assert not driver.valid_copilot_frame_order(
        ["step_started", "tool_result", "citations", "assistant_message", "run_completed"]
    )
    # a failed run is never valid
    assert not driver.valid_copilot_frame_order(
        ["run_started", "tool_result", "run_failed", "run_completed"]
    )
    # missing required payloads
    assert not driver.valid_copilot_frame_order(
        ["run_started", "assistant_message", "run_completed"]
    )


def test_smoke_page_paths_use_slugs_not_uuids() -> None:
    for path in driver.SMOKE_PAGES:
        assert "manufacturing-demo" in path or path == "/"
        for fragment in ("01a1", "f784"):
            assert fragment not in path


def test_scenario_investigation_contracts() -> None:
    assert len(driver.SCENARIO_PAGES) == 4
    assert len(driver.SCENARIO_INVESTIGATIONS) == 4
    assert {item[0] for item in driver.SCENARIO_INVESTIGATIONS} == {
        "S1 quality",
        "S2 supply",
        "S3 equipment",
        "S4 fulfillment",
    }
    for _, endpoint, required_key, evidence_key in driver.SCENARIO_INVESTIGATIONS:
        assert endpoint.startswith((
            "quality-incidents/",
            "supply-risk-incidents/",
            "equipment-risks/",
            "fulfillment-risks/",
        ))
        assert required_key and evidence_key


def test_constants() -> None:
    assert driver.TENANT_SLUG == "acme"
    assert driver.PROJECT_SLUG == "manufacturing-demo"
    assert driver.THREAD_TITLE == "d8-rehearsal"
    assert driver.COPILOT_PROMPT.startswith("查询")
    assert driver.STEP_TIMEOUT_SECONDS >= 300
    assert driver.DELIVERY_DEADLINE_SECONDS >= 60


def test_check_is_failing_when_not_ok() -> None:
    from dataclasses import asdict

    check = driver.Check("demo", ok=False, detail="boom")
    assert asdict(check)["ok"] is False
