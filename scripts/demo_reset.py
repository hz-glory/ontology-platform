"""Reset the demo database to the committed deterministic demo state.

D8-T1: one command rebuilds the demo from scratch — truncate every data
table, drop demo-created schemas, regenerate the deterministic manufacturing
sources, re-run the retail and manufacturing seeds, and restore the semantic
indexes that the live demo and ``make agent-eval`` rely on.

A full rebuild takes ~9 minutes (the 210k-object manufacturing import
dominates), so the script normally restores a physical ``pg_dump`` snapshot
of a verified demo state instead: resets run well under two minutes and also
reconstruct exact sequences, semantic indexes, and audit history. A snapshot
is only used when its recorded alembic revision equals the migration head
installed in the target database; otherwise the reset falls back to the slow
but always-correct full rebuild.

Operator flows:
- ``make demo-rebuild``: full rebuild from generated sources. Run after
  migrations or source generators changed.
- ``make demo-snapshot``: capture the current verified state as snapshot plus
  a sidecar meta file (alembic revision).
- ``make demo-reset``: truncate, then prefer snapshot restore; fall back to
  full rebuild when no matching snapshot exists.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.engine import Engine, make_url
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.settings import get_settings
from odp_db.embedding_service import SemanticSearchService
from odp_db.models import Project, Tenant

REPO_ROOT = Path(__file__).resolve().parent.parent

# Semantic indexes the live demo and the semantic-defects golden case need
# (D6-T5): quality investigation uses Defect, semantic demo shows PurchaseOrder.
REINDEX_TYPES = ("Defect", "PurchaseOrder")
# Demo-scoped extra schema created by the manufacturing seeds; recreated by them.
DEMOS_SCHEMA = "writeback"
# Expected demo object volume after the manufacturing import (>1w makes the
# "is the demo actually populated" check meaningful).
EXPECTED_MIN_OBJECTS = 10_000

ARTIFACT_DIR = REPO_ROOT / "artifacts"
SNAPSHOT_DUMP = ARTIFACT_DIR / "demo-snapshot.dump"
SNAPSHOT_META = ARTIFACT_DIR / "demo-snapshot.json"


def build_truncate_statement(tables: list[str], exclude: frozenset[str]) -> str | None:
    """Single TRUNCATE for all data tables, ``alembic_version`` excluded."""

    data_tables = sorted(set(tables) - set(exclude))
    if not data_tables:
        return None
    return (
        "TRUNCATE TABLE "
        + ", ".join(f'"{name}"' for name in data_tables)
        + " RESTART IDENTITY CASCADE"
    )


def truncate_all(engine: Engine) -> None:
    """Truncate every public data table; keep schema and extensions.

    The audit hardening makes ``audit_events`` append-only via triggers
    (0002); a demo reset is an operator action, so the truncate runs with
    replication triggers disabled like the benchmark cleanup does.
    """

    inspector = inspect(engine)
    table_names = inspector.get_table_names(schema="public")
    statement = build_truncate_statement(table_names, frozenset({"alembic_version"}))
    with engine.begin() as connection:
        if statement is not None:
            connection.execute(text("SET LOCAL session_replication_role = replica"))
            connection.execute(text(statement))
            connection.execute(text("SET LOCAL session_replication_role = origin"))
        connection.execute(text(f'DROP SCHEMA IF EXISTS "{DEMOS_SCHEMA}" CASCADE'))


def run_seed_step(label: str, command: list[str], env: dict[str, str]) -> float:
    """Run one deterministic build step; abort loudly when it fails."""

    started = time.perf_counter()
    result = subprocess.run(
        command,
        cwd=REPO_ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(f"{label} failed:\n{result.stdout}\n{result.stderr}")
    return time.perf_counter() - started


def rebuild_semantic_indexes(database_url: str) -> dict[str, dict[str, float | int]]:
    """Restore the per-type indexes the demo and ``make agent-eval`` need."""

    reports: dict[str, dict[str, float | int]] = {}
    engine = create_engine(database_url, pool_pre_ping=True)
    with Session(engine, expire_on_commit=False) as session:
        tenant = session.scalar(select(Tenant).where(Tenant.slug == "acme"))
        if tenant is None:
            raise SystemExit("acme tenant not found after seeding")
        project = session.scalar(
            select(Project).where(
                Project.tenant_id == tenant.id,
                Project.slug == "manufacturing-demo",
            )
        )
        if project is None:
            raise SystemExit("manufacturing-demo project not found after seeding")
        principal = Principal(
            subject="demo-reset",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.OWNER}),
            tenant_id=tenant.id,
            is_development=True,
        )
        service = SemanticSearchService(session)
        for object_type in REINDEX_TYPES:
            started = time.perf_counter()
            report = service.reindex_object_type(project.id, object_type, principal)
            session.commit()
            reports[object_type] = {
                "indexed": report.indexed,
                "seconds": round(time.perf_counter() - started, 1),
            }
    return reports


def verify_reset(engine: Engine) -> dict[str, int]:
    """Post-reset sanity counts the operator can eyeball.

    Raises ``SystemExit`` when the rebuilt demo looks incomplete.
    """

    verification: dict[str, int] = {}
    with engine.connect() as connection:
        counts = connection.execute(
            text(
                "SELECT "
                "(SELECT count(*) FROM objects) AS objects, "
                "(SELECT count(*) FROM agent_threads) AS agent_threads, "
                "(SELECT count(*) FROM connections) AS connections, "
                "(SELECT count(*) FROM object_embeddings) AS semantic_rows, "
                "(SELECT count(*) FROM outbox_events WHERE status = 'pending') AS pending_outbox"
            )
        ).one()
    verification["objects"] = int(counts.objects)
    verification["agent_threads"] = int(counts.agent_threads)
    verification["connections"] = int(counts.connections)
    verification["semantic_rows"] = int(counts.semantic_rows)
    verification["pending_outbox"] = int(counts.pending_outbox)
    if verification["objects"] < EXPECTED_MIN_OBJECTS:
        raise SystemExit(f"seeding looks incomplete: only {verification['objects']} objects")
    if verification["agent_threads"] != 0:
        raise SystemExit("agent threads should be empty right after a reset")
    return verification


def current_revision(engine: Engine) -> str | None:
    """The installed alembic head of the target database, if any."""

    inspector = inspect(engine)
    if "alembic_version" not in inspector.get_table_names(schema="public"):
        return None
    with engine.connect() as connection:
        row = connection.execute(text("SELECT version_num FROM alembic_version")).first()
    return str(row[0]) if row is not None else None


def snapshot_usable(meta: dict[str, Any] | None, revision: str | None) -> bool:
    """True when the snapshot exists and matches the target migration head."""

    if meta is None or revision is None:
        return False
    return meta.get("alembicRevision") == revision


def load_snapshot_meta() -> dict[str, Any] | None:
    if not SNAPSHOT_META.is_file():
        return None
    try:
        meta = json.loads(SNAPSHOT_META.read_text())
    except (OSError, ValueError):
        return None
    if not SNAPSHOT_DUMP.is_file() or not isinstance(meta, dict):
        return None
    return meta


def locate_pg_binary(name: str) -> str:
    """pg_dump/pg_restore live in the uv-managed pgserver install, if anywhere."""

    found = shutil.which(name)
    if found:
        return found
    pattern = str(
        Path.home() / ".cache" / "uv" / "archive-v0" / "*" / "pgserver" / "pginstall" / "bin" / name
    )
    matches = sorted(glob.glob(pattern))
    if matches:
        return matches[0]
    raise SystemExit(
        f"{name} not found: install PostgreSQL client tools or let pgserver provide them "
        f"(looking in {pattern})"
    )


def pg_env(database_url: str) -> dict[str, str]:
    url = make_url(database_url)
    env = dict(os.environ)
    if url.password is not None:
        env["PGPASSWORD"] = url.password
    return env


def pg_connection_args(database_url: str) -> list[str]:
    url = make_url(database_url)
    args: list[str] = []
    if url.host:
        args += ["-h", url.host]
    if url.port:
        args += ["-p", str(url.port)]
    if url.username:
        args += ["-U", url.username]
    if url.database:
        args.append(url.database)
    return args


def capture_snapshot(database_url: str) -> dict[str, Any]:
    """Dump the (verified) current demo state; succeed or abort loudly."""

    ARTIFACT_DIR.mkdir(parents=True, exist_ok=True)
    engine = create_engine(database_url, pool_pre_ping=True)
    revision = current_revision(engine)
    if revision is None:
        raise SystemExit("cannot snapshot: alembic_version is missing (unmigrated database?)")
    started = time.perf_counter()
    result = subprocess.run(
        [
            locate_pg_binary("pg_dump"),
            "-Fc",
            "--file",
            str(SNAPSHOT_DUMP),
            *pg_connection_args(database_url),
        ],
        env=pg_env(database_url),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(f"pg_dump failed:\n{result.stdout}\n{result.stderr}")
    objects = int(engine.connect().execute(text("SELECT count(*) FROM objects")).scalar_one())
    meta = {
        "alembicRevision": revision,
        "objects": objects,
        "bytes": SNAPSHOT_DUMP.stat().st_size,
        "createdAt": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }
    SNAPSHOT_META.write_text(json.dumps(meta, ensure_ascii=False, indent=2))
    meta["seconds"] = round(time.perf_counter() - started, 2)
    return meta


def restore_snapshot(database_url: str, dump: Path = SNAPSHOT_DUMP) -> float:
    """Restore the snapshot over the current database (``--clean`` handles drops)."""

    started = time.perf_counter()
    result = subprocess.run(
        [
            locate_pg_binary("pg_restore"),
            "--clean",
            "--if-exists",
            "--no-owner",
            "--no-privileges",
            "--jobs",
            "4",
            "--dbname",
            make_url(database_url)
            .render_as_string(hide_password=True)
            .replace("postgresql+psycopg://", "postgresql://"),
            str(dump),
        ],
        env=pg_env(database_url),
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(f"pg_restore failed:\n{result.stdout}\n{result.stderr}")
    return time.perf_counter() - started


def reset_via_rebuild(engine: Engine, env: dict[str, str]) -> dict[str, float]:
    """Truncate, regenerate sources, seed retail + manufacturing, rebuild indexes."""

    timings: dict[str, float] = {}
    truncate_started = time.perf_counter()
    truncate_all(engine)
    timings["truncate"] = time.perf_counter() - truncate_started

    timings["demoData"] = run_seed_step(
        "demo data generation",
        [sys.executable, "-m", "odp_db.demo_manufacturing", "--clean"],
        env,
    )
    timings["retail"] = run_seed_step("retail seed", [sys.executable, "scripts/seed.py"], env)
    timings["manufacturing"] = run_seed_step(
        "manufacturing seed",
        [sys.executable, "scripts/demo_seed.py"],
        env,
    )

    index_started = time.perf_counter()
    rebuild_semantic_indexes(env["DATABASE_URL"])
    timings["semanticIndexes"] = time.perf_counter() - index_started
    return timings


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database-url", default=None, help="override DATABASE_URL")
    parser.add_argument(
        "--mode",
        choices=("auto", "restore", "rebuild"),
        default="auto",
        help="restore a matching snapshot, rebuild from sources, or auto (prefer restore)",
    )
    parser.add_argument(
        "--snapshot-only",
        action="store_true",
        help="do not reset: capture the current verified database state as snapshot",
    )
    parser.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    parser.add_argument("--json", action="store_true", help="print a machine-readable summary")
    args = parser.parse_args(argv)

    settings = get_settings()
    database_url = args.database_url or settings.database_url
    if "odp_test" in database_url:
        raise SystemExit("refusing to run demo reset against the test database")
    if not args.yes and not args.json:
        answer = input(
            f"This ERASES all data in {database_url!r} and reseeds the demo.\nContinue? [y/N] "
        )
        if answer.strip().lower() not in {"y", "yes"}:
            raise SystemExit("cancelled")

    overall_started = time.perf_counter()
    env = dict(os.environ, DATABASE_URL=database_url)
    engine = create_engine(database_url, pool_pre_ping=True)

    if args.snapshot_only:
        engine.dispose()
        meta = capture_snapshot(database_url)
        if args.json:
            print(json.dumps({"snapshot": meta}, ensure_ascii=False, indent=2))
        else:
            print(
                f"snapshot written: {SNAPSHOT_DUMP} ({meta['bytes'] / 1_000_000:.1f} MB, "
                f"{meta['seconds']:.1f}s, alembicRevision={meta['alembicRevision']})"
            )
        return

    revision = current_revision(engine)
    snapshot_meta = load_snapshot_meta()
    use_snapshot = args.mode in ("auto", "restore") and snapshot_usable(snapshot_meta, revision)
    summary: dict[str, Any] = {
        "databaseUrl": database_url,
        "path": "restore" if use_snapshot else "rebuild",
    }

    if use_snapshot:
        assert snapshot_meta is not None
        summary["snapshot"] = {
            "alembicRevision": snapshot_meta["alembicRevision"],
            "createdAt": snapshot_meta.get("createdAt"),
        }
        engine.dispose()
        truncate_started = time.perf_counter()
        truncate_all(create_engine(database_url, pool_pre_ping=True))
        summary["truncateSeconds"] = round(time.perf_counter() - truncate_started, 2)
        restore_seconds = restore_snapshot(database_url)
        summary["restoreSeconds"] = round(restore_seconds, 2)
    else:
        timings = reset_via_rebuild(engine, env)
        summary["truncateSeconds"] = round(timings["truncate"], 2)
        summary["seedSteps"] = {
            key: round(timings[key], 2) for key in ("demoData", "retail", "manufacturing")
        }
        summary["semanticIndexesSeconds"] = round(timings["semanticIndexes"], 2)

    verification = verify_reset(create_engine(database_url, pool_pre_ping=True))
    summary["verification"] = verification
    summary["totalSeconds"] = round(time.perf_counter() - overall_started, 2)

    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return
    path = summary["path"]
    if path == "restore":
        print(
            f"reset complete in {summary['totalSeconds']:.1f}s via snapshot restore "
            f"(truncate {summary['truncateSeconds']:.1f}s, restore {summary['restoreSeconds']:.1f}s)"
        )
    else:
        seeds = summary["seedSteps"]
        print(
            f"reset complete in {summary['totalSeconds']:.1f}s via full rebuild "
            f"(truncate {summary['truncateSeconds']:.1f}s, "
            f"data {seeds['demoData']:.1f}s + retail {seeds['retail']:.1f}s + "
            f"manufacturing {seeds['manufacturing']:.1f}s, "
            f"semantic {summary['semanticIndexesSeconds']:.1f}s)"
        )
    print(f"verification: {verification}")


if __name__ == "__main__":
    main()
