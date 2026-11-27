"""Overlay plan/apply tests (R4-6)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from odp_core.ontology import (
    OverlayError,
    apply_overlay,
    load_document,
    plan_overlay,
    validate_pack_semantics,
)

ROOT = Path(__file__).resolve().parents[1]
PACK = ROOT / "schema/examples/retail-supply-chain.pack.yaml"
OVERLAY = ROOT / "schema/examples/acme-retail.overlay.yaml"
OVERLAY_SCHEMA = ROOT / "schema/odp-ontology-overlay.schema.json"


def _load(path: Path) -> dict[str, Any]:
    pack = load_document(path)
    assert isinstance(pack, dict)
    return pack


def test_overlay_plan_and_apply() -> None:
    base = _load(PACK)
    overlay = _load(OVERLAY)
    steps = plan_overlay(base, overlay)
    assert len(steps) >= 1
    assert steps[0]["op"] in {"add", "replace", "remove"}

    merged = apply_overlay(base, overlay)
    assert merged is not base
    order = next(item for item in merged["spec"]["objectTypes"] if item["apiName"] == "Order")
    assert any(item["apiName"] == "riskScore" for item in order["properties"])

    validation = validate_pack_semantics(merged)
    assert validation.ok, [issue.to_dict() for issue in validation.errors]


def test_overlay_rejects_invalid_target() -> None:
    base = _load(PACK)
    overlay = _load(OVERLAY)
    overlay["spec"]["patches"][0]["target"]["apiName"] = "MissingType"
    with pytest.raises(OverlayError):
        plan_overlay(base, overlay)
