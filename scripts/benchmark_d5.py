"""D5 performance baseline over a disposable 100k-object project.

The benchmark seeds a deterministic project in the configured database, runs
warm-up plus repeated service-level queries, reports p50/p95/max timings, and
fails when the public D5 thresholds are exceeded:

* object list p95 < 300 ms
* grouped aggregation p95 < 1000 ms

Search and facet timings are reported for visibility but are not gated.
The disposable tenant is removed afterwards unless ``--keep`` is passed.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import uuid
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from time import perf_counter
from typing import Any

from sqlalchemy import create_engine, insert, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.settings import get_settings
from odp_db.models import ObjectRecord, Project, Tenant
from odp_db.object_service import AggregateMetric, ObjectFilter, ObjectService
from odp_db.ontology_service import OntologyService

BENCHMARK_TENANT_ID = uuid.uuid5(uuid.NAMESPACE_URL, "odp-benchmark/tenant")
BENCHMARK_PROJECT_ID = uuid.uuid5(uuid.NAMESPACE_URL, "odp-benchmark/project")
BENCHMARK_TENANT_SLUG = "odp-benchmark"
BENCHMARK_PROJECT_SLUG = "d5-performance"
BENCHMARK_OBJECT_TYPE = "Operation"
DEFAULT_OBJECT_COUNT = 100_000
DEFAULT_RUNS = 30
DEFAULT_WARMUP = 3
LIST_THRESHOLD_MS = 300.0
AGGREGATE_THRESHOLD_MS = 1_000.0

_STATUSES = ("pending", "in_progress", "completed", "skipped")


@dataclass(frozen=True, slots=True)
class BenchmarkCase:
    name: str
    description: str
    threshold_ms: float | None
    run: Callable[[ObjectService], int]


@dataclass(frozen=True, slots=True)
class TimingSummary:
    name: str
    description: str
    runs: int
    p50_ms: float
    p95_ms: float
    max_ms: float
    mean_ms: float
    threshold_ms: float | None
    passed: bool
    rows: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "runs": self.runs,
            "p50Ms": round(self.p50_ms, 3),
            "p95Ms": round(self.p95_ms, 3),
            "maxMs": round(self.max_ms, 3),
            "meanMs": round(self.mean_ms, 3),
            "thresholdMs": self.threshold_ms,
            "passed": self.passed,
            "rows": self.rows,
        }


def percentile(values: Sequence[float], quantile: float) -> float:
    """Return the nearest-rank percentile for a non-empty sample."""

    if not values:
        raise ValueError("cannot compute a percentile of an empty sample")
    if not 0 < quantile <= 1:
        raise ValueError("quantile must be in (0, 1]")
    ordered = sorted(values)
    index = max(0, math.ceil(quantile * len(ordered)) - 1)
    return ordered[index]


def summarize_timing(
    name: str,
    description: str,
    samples_ms: Sequence[float],
    *,
    threshold_ms: float | None,
    rows: int,
) -> TimingSummary:
    p95 = percentile(samples_ms, 0.95)
    return TimingSummary(
        name=name,
        description=description,
        runs=len(samples_ms),
        p50_ms=percentile(samples_ms, 0.5),
        p95_ms=p95,
        max_ms=max(samples_ms),
        mean_ms=sum(samples_ms) / len(samples_ms),
        threshold_ms=threshold_ms,
        passed=threshold_ms is None or p95 < threshold_ms,
        rows=rows,
    )


def operation_record(
    tenant_id: uuid.UUID,
    project_id: uuid.UUID,
    index: int,
) -> dict[str, Any]:
    """Return one deterministic Operation row for the benchmark project."""

    return {
        "tenant_id": tenant_id,
        "project_id": project_id,
        "object_type": BENCHMARK_OBJECT_TYPE,
        "primary_key": f"OP-{index:06d}",
        "title": f"OP-{index:06d}",
        "revision": 1,
        "data": {
            "operationId": f"OP-{index:06d}",
            "sequenceNumber": f"{(index % 100) + 1:03d}",
            "name": f"Operation {index:06d}",
            "status": _STATUSES[index % len(_STATUSES)],
            "plannedMinutes": 5 + (index % 120),
            "actualMinutes": 5 + (index % 120) + (index % 7),
            "workOrderId": f"WO-{index % 20_000:05d}",
            "workCenterId": f"WC-{index % 40:03d}",
        },
    }


def operation_batches(
    tenant_id: uuid.UUID,
    project_id: uuid.UUID,
    count: int,
    *,
    batch_size: int = 2_000,
) -> Iterator[list[dict[str, Any]]]:
    """Yield insert-ready Operation records in bounded batches."""

    for start in range(0, count, batch_size):
        stop = min(count, start + batch_size)
        yield [operation_record(tenant_id, project_id, index) for index in range(start, stop)]


def _database_url(explicit: str | None) -> str:
    if explicit:
        return explicit
    return os.environ.get("ODP_BENCH_DATABASE_URL") or get_settings().database_url


def _cleanup(engine: Engine) -> None:
    """Remove the disposable benchmark tenant without per-object FK scans.

    Deleting 100k objects through the normal cascade makes PostgreSQL probe
    ``object_links`` for every row, which is far slower than the benchmark
    itself. The benchmark never creates links or executions, so remove its
    objects and audit events directly with replication triggers disabled, then
    let the small remaining cascade remove the tenant.
    """

    with engine.begin() as connection:
        connection.execute(text("SET LOCAL session_replication_role = replica"))
        connection.execute(
            text("DELETE FROM object_links WHERE tenant_id = :tenant_id"),
            {"tenant_id": BENCHMARK_TENANT_ID},
        )
        connection.execute(
            text("DELETE FROM objects WHERE tenant_id = :tenant_id"),
            {"tenant_id": BENCHMARK_TENANT_ID},
        )
        connection.execute(
            text("DELETE FROM audit_events WHERE tenant_id = :tenant_id"),
            {"tenant_id": BENCHMARK_TENANT_ID},
        )
        connection.execute(text("SET LOCAL session_replication_role = origin"))
        connection.execute(
            text("DELETE FROM tenants WHERE id = :tenant_id"),
            {"tenant_id": BENCHMARK_TENANT_ID},
        )


def _seed(engine: Engine, object_count: int) -> None:
    _cleanup(engine)
    principal = Principal(
        subject="odp-benchmark",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=BENCHMARK_TENANT_ID,
        is_development=True,
    )
    with Session(engine, expire_on_commit=False) as session:
        session.add(
            Tenant(
                id=BENCHMARK_TENANT_ID,
                slug=BENCHMARK_TENANT_SLUG,
                name="ODP Performance Benchmark",
            )
        )
        session.flush()
        session.add(
            Project(
                id=BENCHMARK_PROJECT_ID,
                tenant_id=BENCHMARK_TENANT_ID,
                slug=BENCHMARK_PROJECT_SLUG,
                name="D5 Performance Baseline",
            )
        )
        session.commit()

    with Session(engine, expire_on_commit=False) as session:
        ontology = OntologyService(session)
        installed = ontology.install_template(BENCHMARK_PROJECT_ID, "discrete-manufacturing", principal)
        ontology.publish(BENCHMARK_PROJECT_ID, installed.draft.revision, principal)
        session.commit()

    with Session(engine) as session:
        for batch in operation_batches(BENCHMARK_TENANT_ID, BENCHMARK_PROJECT_ID, object_count):
            session.execute(insert(ObjectRecord), batch)
            session.commit()
        session.execute(text("ANALYZE objects"))
        session.commit()


def _measure(
    engine: Engine,
    case: BenchmarkCase,
    *,
    runs: int,
    warmup: int,
) -> TimingSummary:
    rows = 0
    with Session(engine, expire_on_commit=False) as session:
        service = ObjectService(session)
        for _ in range(warmup):
            rows = case.run(service)
        samples_ms: list[float] = []
        for _ in range(runs):
            started = perf_counter()
            rows = case.run(service)
            samples_ms.append((perf_counter() - started) * 1_000)
    return summarize_timing(
        case.name,
        case.description,
        samples_ms,
        threshold_ms=case.threshold_ms,
        rows=rows,
    )


def _benchmark_cases() -> tuple[BenchmarkCase, ...]:
    def list_first_page(service: ObjectService) -> int:
        page = service.list_objects(
            BENCHMARK_PROJECT_ID,
            BENCHMARK_OBJECT_TYPE,
            _PRINCIPAL,
            limit=50,
        )
        return len(page.items)

    def list_filtered(service: ObjectService) -> int:
        page = service.list_objects(
            BENCHMARK_PROJECT_ID,
            BENCHMARK_OBJECT_TYPE,
            _PRINCIPAL,
            limit=50,
            filters=(ObjectFilter("status", "eq", "completed"),),
        )
        return len(page.items)

    def list_deep_page(service: ObjectService) -> int:
        page = service.list_objects(
            BENCHMARK_PROJECT_ID,
            BENCHMARK_OBJECT_TYPE,
            _PRINCIPAL,
            limit=50,
            offset=50_000,
        )
        return len(page.items)

    def aggregate_by_status(service: ObjectService) -> int:
        result = service.aggregate_objects(
            BENCHMARK_PROJECT_ID,
            BENCHMARK_OBJECT_TYPE,
            _PRINCIPAL,
            group_by=("status",),
            metrics=(
                AggregateMetric("count"),
                AggregateMetric("sum", "plannedMinutes"),
            ),
        )
        return len(result.rows)

    def search_primary_key(service: ObjectService) -> int:
        page = service.list_objects(
            BENCHMARK_PROJECT_ID,
            BENCHMARK_OBJECT_TYPE,
            _PRINCIPAL,
            limit=50,
            query="OP-050000",
        )
        return len(page.items)

    def search_property(service: ObjectService) -> int:
        page = service.list_objects(
            BENCHMARK_PROJECT_ID,
            BENCHMARK_OBJECT_TYPE,
            _PRINCIPAL,
            limit=50,
            query="Operation 050000",
        )
        return len(page.items)

    def facets(service: ObjectService) -> int:
        result = service.facet_objects(
            BENCHMARK_PROJECT_ID,
            BENCHMARK_OBJECT_TYPE,
            _PRINCIPAL,
            facets=("status", "workCenterId"),
            limit=10,
        )
        return sum(len(facet.values) for facet in result.facets)

    return (
        BenchmarkCase(
            "list-first-page",
            "50 rows, first page, default order",
            LIST_THRESHOLD_MS,
            list_first_page,
        ),
        BenchmarkCase(
            "list-filtered",
            "50 rows filtered by status=completed",
            None,
            list_filtered,
        ),
        BenchmarkCase(
            "list-deep-page",
            "50 rows at offset 50,000",
            None,
            list_deep_page,
        ),
        BenchmarkCase(
            "aggregate-group-by",
            "count and sum(plannedMinutes) grouped by status",
            AGGREGATE_THRESHOLD_MS,
            aggregate_by_status,
        ),
        BenchmarkCase(
            "search-primary-key",
            "search for OP-050000",
            None,
            search_primary_key,
        ),
        BenchmarkCase(
            "search-property",
            "search for Operation 050000",
            None,
            search_property,
        ),
        BenchmarkCase(
            "facets",
            "status and workCenterId value counts",
            None,
            facets,
        ),
    )


_PRINCIPAL = Principal(
    subject="odp-benchmark",
    actor_type=ActorType.DEVELOPMENT,
    roles=frozenset({Role.OWNER}),
    tenant_id=BENCHMARK_TENANT_ID,
    is_development=True,
)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None, help="default: $ODP_BENCH_DATABASE_URL or DATABASE_URL")
    parser.add_argument("--objects", type=int, default=DEFAULT_OBJECT_COUNT)
    parser.add_argument("--runs", type=int, default=DEFAULT_RUNS)
    parser.add_argument("--warmup", type=int, default=DEFAULT_WARMUP)
    parser.add_argument("--keep", action="store_true", help="keep the disposable benchmark tenant")
    parser.add_argument("--json", type=Path, default=None, help="also write results as JSON")
    return parser


def _print_results(summaries: Sequence[TimingSummary]) -> None:
    header = (
        f"{'case':22} {'p50 ms':>9} {'p95 ms':>9} {'max ms':>9} "
        f"{'threshold':>10} {'rows':>5}  result"
    )
    print(header)
    print("-" * len(header))
    for summary in summaries:
        threshold = "-" if summary.threshold_ms is None else f"{summary.threshold_ms:.0f} ms"
        result = "pass" if summary.passed else "FAIL"
        print(
            f"{summary.name:22} {summary.p50_ms:9.1f} {summary.p95_ms:9.1f} "
            f"{summary.max_ms:9.1f} {threshold:>10} {summary.rows:5d}  {result}"
        )


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.objects < 1:
        raise SystemExit("--objects must be positive")
    if args.runs < 1 or args.warmup < 0:
        raise SystemExit("--runs must be positive and --warmup non-negative")

    engine = create_engine(_database_url(args.database_url), pool_pre_ping=True)
    summaries: list[TimingSummary] = []
    try:
        print(f"seeding {args.objects:,} {BENCHMARK_OBJECT_TYPE} objects ...")
        _seed(engine, args.objects)
        print("running benchmark ...")
        for case in _benchmark_cases():
            summary = _measure(
                engine,
                case,
                runs=args.runs,
                warmup=args.warmup,
            )
            summaries.append(summary)
            print(
                f"  {summary.name:22} p95={summary.p95_ms:7.1f} ms"
                f"  {'pass' if summary.passed else 'FAIL'}"
            )

        print()
        print(f"database: {engine.url.render_as_string(hide_password=True)}")
        print(f"objects: {args.objects:,}  runs: {args.runs}  warmup: {args.warmup}")
        print()
        _print_results(summaries)

        if args.json is not None:
            args.json.write_text(
                json.dumps(
                    {
                        "objects": args.objects,
                        "runs": args.runs,
                        "warmup": args.warmup,
                        "results": [summary.to_dict() for summary in summaries],
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
            print(f"\nJSON written to {args.json}")

        failed = [summary for summary in summaries if not summary.passed]
        if failed:
            print(f"\n{len(failed)} threshold(s) missed: {', '.join(item.name for item in failed)}")
            return 1
        print("\nall gated thresholds passed")
        return 0
    finally:
        if not args.keep:
            _cleanup(engine)
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
