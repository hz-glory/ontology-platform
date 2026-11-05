"""Unit tests for deterministic D5 benchmark helpers."""

from __future__ import annotations

import importlib.util
import sys
import uuid
from pathlib import Path
from types import ModuleType

import pytest

_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "benchmark_d5.py"


def _load_benchmark() -> ModuleType:
    spec = importlib.util.spec_from_file_location("benchmark_d5", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


benchmark = _load_benchmark()


def test_percentile_uses_nearest_rank() -> None:
    values = list(range(1, 21))

    assert benchmark.percentile(values, 0.5) == 10
    assert benchmark.percentile(values, 0.95) == 19
    assert benchmark.percentile(values, 1.0) == 20
    assert benchmark.percentile([7.0], 0.95) == 7.0


def test_percentile_rejects_invalid_samples() -> None:
    with pytest.raises(ValueError):
        benchmark.percentile([], 0.95)
    with pytest.raises(ValueError):
        benchmark.percentile([1.0], 0)


def test_operation_record_is_deterministic() -> None:
    tenant_id = uuid.UUID("11111111-1111-1111-1111-111111111111")
    project_id = uuid.UUID("22222222-2222-2222-2222-222222222222")

    first = benchmark.operation_record(tenant_id, project_id, 42)
    second = benchmark.operation_record(tenant_id, project_id, 42)

    assert first == second
    assert first["primary_key"] == "OP-000042"
    assert first["title"] == "OP-000042"
    assert first["data"] == {
        "operationId": "OP-000042",
        "sequenceNumber": "043",
        "name": "Operation 000042",
        "status": "completed",
        "plannedMinutes": 47,
        "actualMinutes": 47,
        "workOrderId": "WO-00042",
        "workCenterId": "WC-002",
    }


def test_operation_batches_cover_the_requested_range() -> None:
    tenant_id = uuid.uuid4()
    project_id = uuid.uuid4()

    batches = list(
        benchmark.operation_batches(tenant_id, project_id, 5_000, batch_size=2_000)
    )

    assert [len(batch) for batch in batches] == [2_000, 2_000, 1_000]
    assert batches[0][0]["primary_key"] == "OP-000000"
    assert batches[-1][-1]["primary_key"] == "OP-004999"


def test_summarize_timing_gates_only_configured_thresholds() -> None:
    passing = benchmark.summarize_timing(
        "list",
        "list first page",
        [10.0, 20.0, 30.0],
        threshold_ms=31.0,
        rows=50,
    )
    failing = benchmark.summarize_timing(
        "list",
        "list first page",
        [10.0, 20.0, 30.0],
        threshold_ms=30.0,
        rows=50,
    )
    reporting = benchmark.summarize_timing(
        "search",
        "search timing only",
        [10.0, 20.0, 30.0],
        threshold_ms=None,
        rows=1,
    )

    assert passing.p95_ms == 30.0
    assert passing.passed is True
    assert failing.passed is False
    assert reporting.passed is True
