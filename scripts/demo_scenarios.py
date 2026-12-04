"""One-command failure scenarios for the manufacturing demo (D8-T2).

Each helper injects a reversible fault so a presenter can show how the
platform surfaces a real operational failure, then restore the demo state:

- ``sync-fail``       point a demo source connection at a nonexistent
                      directory; the next (or ``--trigger``) mapping sync
                      fails visibly.
- ``sync-fix``        restore the original directory and prove syncs recover.
- ``writeback-fail``  rename the demo ERP writeback table so approved action
                      deliveries dead-letter in the outbox.
- ``writeback-fix``   rename it back; dead events replay from the UI.
- ``approval-reject`` no fault: prints the documented rejection steps (the
                      rejection itself is a normal approval decision made
                      through the API).
- ``status``          read-only report of both fault points and recent runs.

Projects are resolved by slug (never by UUID: demo resets rebuild them).
Reset everything with ``make demo-reset`` between rehearsals.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.integration_service import IntegrationService, SyncFailed
from odp_db.models import (
    Connection,
    ObjectMapping,
    OutboxEvent,
    Project,
    SyncRun,
    Tenant,
)
from odp_db.session import SessionLocal

TENANT_SLUG = "acme"
PROJECT_SLUG = "manufacturing-demo"

# The MES source is the smallest visible sync surface in the demo (50 work
# centers) and sits one click from the integrations board.
DEFAULT_SOURCE_CONNECTION = "MES demo source"
DEFAULT_MAPPING_OBJECT_TYPE = "WorkCenter"

# Marker appended to the connection basePath while the sync fault is active.
OFFLINE_SUFFIX = "__demo_source_offline__"

# Demo writeback target (must match packages/db/odp_db/demo_seed.py).
WRITEBACK_SCHEMA = "writeback"
WRITEBACK_TABLE = "erp_production_order_release"
OFFLINE_TABLE_SUFFIX = "__demo_offline"

TENANT = TENANT_SLUG
INTEGRATIONS_PAGE = f"/w/{TENANT}/p/{PROJECT_SLUG}/ontology/integrations"
EXECUTIONS_PAGE = f"/w/{TENANT}/p/{PROJECT_SLUG}/ontology/actions/executions"
CONTROL_TOWER_PAGE = f"/w/{TENANT}/p/{PROJECT_SLUG}/control-tower"


# -- pure helpers (unit-tested) --------------------------------------------


def target_base_path(original: str) -> str:
    """The broken basePath used while the sync fault is active."""

    stripped = original.rstrip("/")
    return f"{stripped}/{OFFLINE_SUFFIX}"


def is_broken_config(config: dict[str, Any]) -> bool:
    """True when the connection basePath carries the offline marker."""

    base = config.get("basePath")
    return isinstance(base, str) and base.rstrip("/").endswith(OFFLINE_SUFFIX)


def break_base_path(config: dict[str, Any]) -> dict[str, Any]:
    """Return a copy of a CSV connection config pointing at a dead path."""

    if "basePath" not in config:
        raise ValueError("connection config has no basePath")
    if is_broken_config(config):
        raise ValueError("connection basePath is already broken")
    broken = dict(config)
    broken["basePath"] = target_base_path(str(config["basePath"]))
    return broken


def restore_base_path(config: dict[str, Any]) -> dict[str, Any] | None:
    """Undo ``break_base_path``; None when the config is not broken."""

    if not is_broken_config(config):
        return None
    restored = dict(config)
    base = str(restored["basePath"]).rstrip("/")
    reduced = base[: len(base) - len(OFFLINE_SUFFIX)].rstrip("/")
    restored["basePath"] = reduced or str(config["basePath"])
    return restored


def offline_table_name(table: str) -> str:
    """Name of the writeback table while the dead-letter fault is active."""

    return f"{table}{OFFLINE_TABLE_SUFFIX}"


def writeback_rename_statement(schema: str, table: str, new_name: str) -> str:
    return f'ALTER TABLE "{schema}"."{table}" RENAME TO "{new_name}"'


# -- runtime helpers --------------------------------------------------------


def dev_principal(tenant_id: Any) -> Principal:
    """OWNER development principal, mirroring the operator scripts."""

    return Principal(
        subject="demo-scenario",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )


def resolve_project(session: Session) -> tuple[Tenant, Project]:
    tenant = session.scalar(select(Tenant).where(Tenant.slug == TENANT_SLUG))
    if tenant is None:
        raise SystemExit(f"tenant not found: {TENANT_SLUG}")
    project = session.scalar(
        select(Project).where(
            Project.tenant_id == tenant.id,
            Project.slug == PROJECT_SLUG,
        )
    )
    if project is None:
        raise SystemExit(f"project not found: {TENANT_SLUG}/{PROJECT_SLUG}")
    return tenant, project


def get_connection(session: Session, project_id: Any, name: str) -> Connection:
    connection = session.scalar(
        select(Connection).where(
            Connection.project_id == project_id,
            Connection.name == name,
        )
    )
    if connection is None:
        raise SystemExit(f"connection not found: {name}")
    return connection


def get_mapping(session: Session, project_id: Any, object_type: str) -> ObjectMapping:
    mapping = session.scalar(
        select(ObjectMapping).where(
            ObjectMapping.project_id == project_id,
            ObjectMapping.object_type == object_type,
        )
    )
    if mapping is None:
        raise SystemExit(f"object mapping not found: {object_type}")
    return mapping


def table_exists(session: Session, schema: str, name: str) -> bool:
    row: Any = session.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM information_schema.tables "
            "WHERE table_schema = :schema AND table_name = :name)"
        ),
        {"schema": schema, "name": name},
    ).scalar_one()
    return bool(row)


def set_connection_config(
    session: Session,
    connection: Connection,
    config: dict[str, Any],
) -> None:
    """Persist a connection config the same way the demo seeds refresh them."""

    connection.config_json = config
    connection.status = "untested"
    connection.last_error = None
    session.commit()


def trigger_sync(
    session: Session,
    project: Project,
    mapping: ObjectMapping,
) -> tuple[str, str | None]:
    """Run one mapping sync in-process; return (status, run id)."""

    try:
        view = IntegrationService(session).sync_mapping(
            mapping.id,
            dev_principal(project.tenant_id),
            mode="full",
        )
    except SyncFailed:
        session.rollback()
        # The failure handler inside the service persists the failed run.
        last = session.scalar(
            select(SyncRun)
            .where(
                SyncRun.mapping_id == mapping.id,
                SyncRun.status == "failed",
            )
            .order_by(SyncRun.started_at.desc())
            .limit(1)
        )
        if last is None:
            raise SystemExit("sync failed but no failed run was recorded") from None
        return "failed", str(last.id)
    return view.status, str(view.id)


def _expect_sync_failure(session: Session, project: Project, mapping: ObjectMapping) -> None:
    status, identifier = trigger_sync(session, project, mapping)
    if status != "failed":
        print(f"UNEXPECTED: sync {status} (run {identifier})")
        print("fix the fault with the matching *-fix command, or demo-reset")
        return
    run = session.get(SyncRun, identifier)
    reason = getattr(run, "error", None) if run else None
    print(f"sync failed as intended: run={identifier} reason={reason}")


# -- scenario commands ------------------------------------------------------


def cmd_sync_fail(session: Session, args: argparse.Namespace) -> None:
    project = resolve_project(session)[1]
    connection = get_connection(session, project.id, args.connection)
    if is_broken_config(connection.config_json):
        print("sync-fail is already active; nothing to do")
    else:
        try:
            broken = break_base_path(connection.config_json)
        except ValueError as exc:
            raise SystemExit(f"cannot break connection: {exc}") from exc
        set_connection_config(session, connection, broken)
        print(f"connection {args.connection!r}: basePath -> {broken['basePath']}")
    mapping = get_mapping(session, project.id, args.object_type)
    if args.trigger:
        _expect_sync_failure(session, project, mapping)
    else:
        print(
            f"Sync mapping {args.object_type!r} from the demo UI "
            f"({INTEGRATIONS_PAGE}) and open the run to show the error. "
            "Restore later with: make demo-scenarios args=sync-fix"
        )


def cmd_sync_fix(session: Session, args: argparse.Namespace) -> None:
    project = resolve_project(session)[1]
    connection = get_connection(session, project.id, args.connection)
    restored = restore_base_path(connection.config_json)
    if restored is None:
        print("sync-fail is not active; nothing to restore")
    else:
        set_connection_config(session, connection, restored)
        print(f"connection {args.connection!r}: basePath -> {restored['basePath']}")
    if args.trigger:
        mapping = get_mapping(session, project.id, args.object_type)
        status, identifier = trigger_sync(session, project, mapping)
        print(f"sync result: status={status} run={identifier}")
        if status != "succeeded":
            raise SystemExit("expected the sync to recover; investigate with demo-reset")
    else:
        print("the next UI sync should succeed again")


def cmd_writeback_fail(session: Session) -> None:
    if not table_exists(session, WRITEBACK_SCHEMA, WRITEBACK_TABLE):
        print("writeback-fail is already active; nothing to do")
        return
    new_name = offline_table_name(WRITEBACK_TABLE)
    session.execute(text(writeback_rename_statement(WRITEBACK_SCHEMA, WRITEBACK_TABLE, new_name)))
    session.commit()
    print(f"writeback table {WRITEBACK_SCHEMA}.{WRITEBACK_TABLE} renamed to {new_name!r}")
    print(
        "Now run an ERP release action from the demo (control tower, order page "
        "or Copilot). Its approved delivery dead-letters in the outbox: show the "
        f"dead event with replay button on {EXECUTIONS_PAGE}. "
        "Restore later with: make demo-scenarios args=writeback-fix"
    )


def cmd_writeback_fix(session: Session) -> None:
    if not table_exists(session, WRITEBACK_SCHEMA, offline_table_name(WRITEBACK_TABLE)):
        print("writeback-fail is not active; nothing to restore")
        return
    session.execute(
        text(
            writeback_rename_statement(
                WRITEBACK_SCHEMA,
                offline_table_name(WRITEBACK_TABLE),
                WRITEBACK_TABLE,
            )
        )
    )
    session.commit()
    print(f"writeback table restored: {WRITEBACK_SCHEMA}.{WRITEBACK_TABLE}")
    print(
        "Dead-lettered events can be replayed from the execution page; the next "
        "approved action delivers normally."
    )


def cmd_approval_reject(session: Session) -> None:
    print("No fault is injected: a rejection is a normal approval decision.")
    print("Flow: run a high-risk action (order page or Copilot) until an approval")
    print("proposal appears, then click Reject in the approval inbox or on the")
    print("execution detail page. In dev mode every HTTP request maps to the same")
    print("principal, so self-approval is refused: use a different approver identity.")
    print("Equivalent API call as the approver:")
    print('  curl -X POST "$API/v1/projects/$P/action-executions/$E/reject" \\')
    print("       -H 'content-type: application/json' -d '{\"comment\":\"reason\"}'")
    print("The execution page and audit trail will show REJECTED; business data")
    print("and the source system stay untouched.")


def cmd_status(session: Session, args: argparse.Namespace) -> None:
    tenant, project = resolve_project(session)
    report: dict[str, Any] = {
        "tenant": TENANT_SLUG,
        "project": PROJECT_SLUG,
        "checkedAt": datetime.now(UTC).isoformat(timespec="seconds"),
    }

    connections: dict[str, Any] = {}
    for name in (args.connection, "ERP demo source"):
        connection = session.scalar(
            select(Connection).where(
                Connection.project_id == project.id,
                Connection.name == name,
            )
        )
        if connection is None:
            connections[name] = "missing"
            continue
        connections[name] = {
            "status": connection.status,
            "lastError": connection.last_error,
            "basePath": connection.config_json.get("basePath"),
            "syncFaultActive": is_broken_config(connection.config_json),
        }
    report["connections"] = connections
    report["writebackTableExists"] = table_exists(session, WRITEBACK_SCHEMA, WRITEBACK_TABLE)
    report["writebackFaultActive"] = table_exists(
        session, WRITEBACK_SCHEMA, offline_table_name(WRITEBACK_TABLE)
    )

    runs: list[SyncRun] = list(
        session.scalars(
            select(SyncRun)
            .where(SyncRun.project_id == project.id)
            .order_by(SyncRun.started_at.desc())
            .limit(5)
        )
    )
    report["recentSyncRuns"] = [
        {
            "runId": str(run.id),
            "status": run.status,
            "error": (run.error or "")[:160] or None,
        }
        for run in runs
    ]
    dead_count = int(
        session.scalar(
            select(func.count())
            .select_from(OutboxEvent)
            .where(
                OutboxEvent.project_id == project.id,
                OutboxEvent.status == "dead",
            )
        )
        or 0
    )
    report["deadOutboxEvents"] = dead_count

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return
    print(f"project: {TENANT_SLUG}/{PROJECT_SLUG}")
    for name, detail in connections.items():
        if isinstance(detail, dict):
            print(
                f"connection {name!r}: status={detail['status']} "
                f"syncFaultActive={detail['syncFaultActive']}"
            )
        else:
            print(f"connection {name!r}: {detail}")
    print(
        f"writeback: tableExists={report['writebackTableExists']} "
        f"faultActive={report['writebackFaultActive']}"
    )
    print(f"dead outbox events: {report['deadOutboxEvents']}")
    for run in report["recentSyncRuns"]:  # type: ignore[union-attr]
        print(f"  run {run['runId']}: {run['status']} {run['error'] or ''}")


PARSER = argparse.ArgumentParser(description=__doc__)
JSON_PARENT = argparse.ArgumentParser(add_help=False)
JSON_PARENT.add_argument("--json", action="store_true", help="print a machine-readable report")
FAULT_PARENT = argparse.ArgumentParser(add_help=False, parents=[JSON_PARENT])
FAULT_PARENT.add_argument("--connection", default=DEFAULT_SOURCE_CONNECTION)
SYNC_PARENT = argparse.ArgumentParser(add_help=False, parents=[FAULT_PARENT])
SYNC_PARENT.add_argument("--object-type", default=DEFAULT_MAPPING_OBJECT_TYPE)
SYNC_PARENT.add_argument(
    "--trigger",
    action="store_true",
    help="also run the mapping sync in-process instead of waiting for the UI",
)


def main(argv: list[str] | None = None) -> None:
    sub = PARSER.add_subparsers(dest="command", required=True)
    sub.add_parser(
        "sync-fail", parents=[SYNC_PARENT], help="break a source connection so its sync fails"
    )
    sub.add_parser(
        "sync-fix",
        parents=[SYNC_PARENT],
        help="restore the source connection and (with --trigger) prove recovery",
    )
    sub.add_parser(
        "writeback-fail",
        parents=[JSON_PARENT],
        help="hide the ERP writeback table so deliveries dead-letter",
    )
    sub.add_parser(
        "writeback-fix", parents=[JSON_PARENT], help="reveal the ERP writeback table again"
    )
    sub.add_parser(
        "approval-reject",
        parents=[JSON_PARENT],
        help="print the documented approval-rejection steps",
    )
    sub.add_parser(
        "status", parents=[FAULT_PARENT], help="report both fault points and recent sync runs"
    )

    args = PARSER.parse_args(argv)
    with SessionLocal() as session:
        if args.command == "sync-fail":
            cmd_sync_fail(session, args)
        elif args.command == "sync-fix":
            cmd_sync_fix(session, args)
        elif args.command == "writeback-fail":
            cmd_writeback_fail(session)
        elif args.command == "writeback-fix":
            cmd_writeback_fix(session)
        elif args.command == "approval-reject":
            cmd_approval_reject(session)
        elif args.command == "status":
            cmd_status(session, args)


if __name__ == "__main__":
    main()
