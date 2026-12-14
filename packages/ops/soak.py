"""Deterministic soak / capacity baseline for service-level read paths.

A soak run repeats a fixed read mix over a published project and checks that
latency does not drift, errors stay bounded and resident memory does not grow
without limit. It is a read-only baseline: no writes, no external services and
no model calls. Absolute p50/p95/max timings are reported for capacity planning;
pass/fail uses relative drift, error rate and RSS growth so the check is stable
across machines.
"""

from __future__ import annotations

import math
import resource
import sys
import uuid
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_db.object_service import AggregateMetric, ObjectService

DEFAULT_ITERATIONS = 600
DEFAULT_WARMUP = 10
DEFAULT_MAX_DRIFT_RATIO = 1.5
DEFAULT_MAX_ERROR_RATE = 0.01
DEFAULT_MAX_RSS_GROWTH_MB = 128.0
_WINDOW_RATIO = 0.1


@dataclass(frozen=True, slots=True)
class SoakCase:
    name: str
    description: str
    run: Callable[[ObjectService], int]


@dataclass(frozen=True, slots=True)
class CaseSummary:
    name: str
    description: str
    runs: int
    p50_ms: float
    p95_ms: float
    max_ms: float
    errors: int
    rows: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "runs": self.runs,
            "p50Ms": round(self.p50_ms, 3),
            "p95Ms": round(self.p95_ms, 3),
            "maxMs": round(self.max_ms, 3),
            "errors": self.errors,
            "rows": self.rows,
        }


@dataclass(frozen=True, slots=True)
class SoakReport:
    project_id: uuid.UUID
    object_type: str
    iterations: int
    warmup: int
    cases: tuple[CaseSummary, ...]
    errors: int
    error_rate: float
    early_p95_ms: float
    late_p95_ms: float
    drift_ratio: float
    rss_start_mb: float
    rss_end_mb: float
    rss_growth_mb: float
    passed: bool
    checks: dict[str, bool]

    def to_dict(self) -> dict[str, Any]:
        return {
            "projectId": str(self.project_id),
            "objectType": self.object_type,
            "iterations": self.iterations,
            "warmup": self.warmup,
            "cases": [case.to_dict() for case in self.cases],
            "errors": self.errors,
            "errorRate": round(self.error_rate, 6),
            "earlyP95Ms": round(self.early_p95_ms, 3),
            "lateP95Ms": round(self.late_p95_ms, 3),
            "driftRatio": round(self.drift_ratio, 3),
            "rssStartMb": round(self.rss_start_mb, 1),
            "rssEndMb": round(self.rss_end_mb, 1),
            "rssGrowthMb": round(self.rss_growth_mb, 1),
            "passed": self.passed,
            "checks": dict(self.checks),
        }


def percentile(values: Sequence[float], quantile: float) -> float:
    """Nearest-rank percentile; same definition as the D5 capacity benchmark."""

    if not values:
        raise ValueError("cannot compute a percentile of an empty sample")
    if not 0 < quantile <= 1:
        raise ValueError("quantile must be in (0, 1]")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(quantile * len(ordered)) - 1)]


def window(values: Sequence[float], start: float, end: float) -> list[float]:
    """Return the slice of an ordered-by-time sample between two ratios."""

    if not 0 <= start < end <= 1:
        raise ValueError("window bounds must satisfy 0 <= start < end <= 1")
    first = min(len(values) - 1, int(len(values) * start)) if values else 0
    last = max(first + 1, math.ceil(len(values) * end)) if values else 0
    return list(values[first:last])


def drift_ratio(early_p95: float, late_p95: float) -> float:
    """Late/early p95 ratio; zero baseline with no late latency means stable."""

    if early_p95 <= 0:
        return 1.0 if late_p95 <= 0 else math.inf
    return late_p95 / early_p95


def rss_mb() -> float:
    """Current process resident set size in MiB (peak RSS from the OS)."""

    value = float(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    # macOS reports bytes, Linux reports KiB.
    return value / (1024 * 1024) if sys.platform == "darwin" else value / 1024


def default_cases(
    project_id: uuid.UUID,
    object_type: str,
    principal: Principal,
) -> tuple[SoakCase, ...]:
    """A schema-agnostic read mix that works for any published object type."""

    def list_first_page(service: ObjectService) -> int:
        return len(service.list_objects(project_id, object_type, principal, limit=50).items)

    def keyword_search(service: ObjectService) -> int:
        return len(
            service.list_objects(
                project_id,
                object_type,
                principal,
                query=object_type[:3],
                limit=50,
            ).items
        )

    def count_aggregate(service: ObjectService) -> int:
        return len(
            service.aggregate_objects(
                project_id,
                object_type,
                principal,
                metrics=(AggregateMetric("count"),),
            ).rows
        )

    return (
        SoakCase("list-first-page", "50 rows, first page, default order", list_first_page),
        SoakCase("keyword-search", "50 rows matching a short keyword", keyword_search),
        SoakCase("count-aggregate", "count over the full object type", count_aggregate),
    )


def run_soak(
    session: Session,
    project_id: uuid.UUID,
    object_type: str,
    principal: Principal,
    *,
    iterations: int = DEFAULT_ITERATIONS,
    warmup: int = DEFAULT_WARMUP,
    cases: Sequence[SoakCase] | None = None,
    max_drift_ratio: float = DEFAULT_MAX_DRIFT_RATIO,
    max_error_rate: float = DEFAULT_MAX_ERROR_RATE,
    max_rss_growth_mb: float = DEFAULT_MAX_RSS_GROWTH_MB,
    on_iteration: Callable[[int, int], None] | None = None,
) -> SoakReport:
    """Run the read mix and return drift/error/memory checks."""

    if iterations < 10 or warmup < 0:
        raise ValueError("iterations must be >= 10 and warmup must be >= 0")
    active_cases = list(cases or default_cases(project_id, object_type, principal))
    if not active_cases:
        raise ValueError("at least one soak case is required")

    service = ObjectService(session)
    samples: dict[str, list[tuple[float, bool, int]]] = {case.name: [] for case in active_cases}
    timeline: list[float] = []
    errors = 0
    rss_start = rss_mb()
    total = warmup + iterations
    for index in range(total):
        case = active_cases[index % len(active_cases)]
        started = perf_counter()
        ok = True
        rows = 0
        try:
            rows = case.run(service)
        except Exception:  # a soak must survive and report individual failures
            ok = False
            errors += 1
        elapsed_ms = (perf_counter() - started) * 1000
        if index >= warmup:
            samples[case.name].append((elapsed_ms, ok, rows))
            timeline.append(elapsed_ms)
        if on_iteration is not None:
            on_iteration(index + 1, total)

    rss_end = rss_mb()
    early = window(timeline, 0.0, _WINDOW_RATIO)
    late = window(timeline, 1.0 - _WINDOW_RATIO, 1.0)
    early_p95 = percentile(early, 0.95) if early else 0.0
    late_p95 = percentile(late, 0.95) if late else 0.0
    ratio = drift_ratio(early_p95, late_p95)
    error_rate = errors / iterations if iterations else 0.0
    growth = max(0.0, rss_end - rss_start)

    summaries = tuple(
        CaseSummary(
            name=case.name,
            description=case.description,
            runs=len(samples[case.name]),
            p50_ms=percentile([sample[0] for sample in samples[case.name]], 0.5),
            p95_ms=percentile([sample[0] for sample in samples[case.name]], 0.95),
            max_ms=max(sample[0] for sample in samples[case.name]),
            errors=sum(0 if sample[1] else 1 for sample in samples[case.name]),
            rows=max((sample[2] for sample in samples[case.name]), default=0),
        )
        for case in active_cases
    )
    checks = {
        "noDrift": ratio <= max_drift_ratio,
        "errorRate": error_rate <= max_error_rate,
        "memoryStable": growth <= max_rss_growth_mb,
    }
    return SoakReport(
        project_id=project_id,
        object_type=object_type,
        iterations=iterations,
        warmup=warmup,
        cases=summaries,
        errors=errors,
        error_rate=error_rate,
        early_p95_ms=early_p95,
        late_p95_ms=late_p95,
        drift_ratio=ratio,
        rss_start_mb=rss_start,
        rss_end_mb=rss_end,
        rss_growth_mb=growth,
        passed=all(checks.values()),
        checks=checks,
    )
