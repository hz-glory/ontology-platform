"""D8 acceptance rehearsal driver: repeat the demo walkthrough end to end.

Each rehearsal follows ``docs/demo-walkthrough.md`` without touching data by
hand: reset → demo pages → agent goldens → one live Copilot SSE turn → the
sync-fail and writeback-failure drills plus an approval rejection → a clean
scenario status → reset again. The outage drill (once) pauses the worker
while a writeback delivery is enqueued, unpauses it, and proves the event
survives with an idempotent, exactly-once write.

Exit code is non-zero when any check fails, so `make demo-rehearsal` doubles
as the acceptance gate. ``--json`` prints a machine-readable summary.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import signal
import subprocess
import sys
import time
import urllib.request
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent

TENANT_SLUG = "acme"
PROJECT_SLUG = "manufacturing-demo"
WEB_BASE = "http://localhost:3000"
API_BASE = "http://127.0.0.1:8000"
MCP_BASE = "http://127.0.0.1:8001"

SCENARIO_PAGES = (
    "/w/acme/p/manufacturing-demo/quality/incidents?inspection=QI-00001",
    "/w/acme/p/manufacturing-demo/supply-risk/incidents?purchaseOrder=PO-00005",
    "/w/acme/p/manufacturing-demo/maintenance?machine=MCH-00001",
    "/w/acme/p/manufacturing-demo/orders/fulfillment?salesOrder=SO-01992",
)

# (name, endpoint path, required key, required nested evidence)
SCENARIO_INVESTIGATIONS = (
    ("S1 quality", "quality-incidents/investigate?inspection=QI-00001", "batch", "defects"),
    ("S2 supply", "supply-risk-incidents/investigate?purchaseOrder=PO-00005", "supplier", "scorecard"),
    ("S3 equipment", "equipment-risks/investigate?machine=MCH-00001", "machine", "oee"),
    ("S4 fulfillment", "fulfillment-risks/investigate?salesOrder=SO-01992", "salesOrder", "fulfillment"),
)

SMOKE_PAGES = (
    "/",
    "/w/acme/p/manufacturing-demo/control-tower",
    "/w/acme/p/manufacturing-demo/quality",
    "/w/acme/p/manufacturing-demo/supply-risk",
    "/w/acme/p/manufacturing-demo/ontology",
    "/w/acme/p/manufacturing-demo/ontology/automations",
    "/w/acme/p/manufacturing-demo/orders",
    "/w/acme/p/manufacturing-demo/orders/SO-00851",
) + SCENARIO_PAGES
COPILOT_PROMPT = "查询最近5个 WorkOrder"
THREAD_TITLE = "d8-rehearsal"

STEP_TIMEOUT_SECONDS = 420
DELIVERY_DEADLINE_SECONDS = 90


@dataclass
class Check:
    name: str
    ok: bool
    detail: str = ""


@dataclass
class RehearsalReport:
    round: int
    checks: list[Check] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return all(check.ok for check in self.checks)


# -- pure helpers ------------------------------------------------------------


def valid_copilot_frame_order(types: list[str]) -> bool:
    """Check the SSE frame sequence for one successful Copilot turn."""

    if not types:
        return False
    return (
        types[0] == "run_started"
        and types[-1] == "run_completed"
        and "tool_result" in types
        and "citations" in types
        and "assistant_message" in types
        and "run_failed" not in types
    )


def http_status(url: str, timeout: float = 15.0) -> int | None:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            return int(response.status)
    except urllib.error.HTTPError as exc:
        return int(exc.code)
    except (urllib.error.URLError, TimeoutError, OSError):
        return None


# -- steps -------------------------------------------------------------------


def run_step(name: str, command: list[str], *, expected: str | None = None) -> Check:
    started = time.perf_counter()
    try:
        result = subprocess.run(
            command,
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            timeout=STEP_TIMEOUT_SECONDS,
        )
    except subprocess.TimeoutExpired:
        return Check(name, ok=False, detail="timed out")
    tail = (result.stdout + ("--" if result.stderr else "") + result.stderr)[-500:]
    ok = result.returncode == 0 and (expected is None or expected in result.stdout)
    if not ok:
        return Check(name, ok=False, detail=tail)
    return Check(name, ok=True, detail=f"{time.perf_counter() - started:.1f}s")


def check_pages() -> list[Check]:
    checks = []
    for path in SMOKE_PAGES:
        status = http_status(f"{WEB_BASE}{path}")
        checks.append(
            Check(
                f"page {path}",
                status == 200,
                f"HTTP {status}" if status != 200 else "200",
            )
        )
    for label, base in (("api", API_BASE), ("mcp", MCP_BASE)):
        status = http_status(f"{base}/healthz")
        checks.append(Check(f"healthz {label}", status == 200, f"HTTP {status}"))
    return checks


def check_agent_eval() -> Check:
    return run_step(
        "agent-eval 6/6",
        [sys.executable, "scripts/agent_eval.py", "--json"],
        expected='"failed": 0',
    )


def check_scenario_investigations() -> list[Check]:
    """Each S1-S4 investigation endpoint must return its anchoring evidence."""

    checks: list[Check] = []
    pid = project_id()
    for name, endpoint, required_key, evidence_key in SCENARIO_INVESTIGATIONS:
        url = f"{API_BASE}/api/v1/projects/{pid}/{endpoint}"
        last_error = ""
        ok = False
        payload: dict[str, Any] = {}
        # A fresh snapshot restore can leave the evidence query cold; retry once.
        for attempt in range(2):
            try:
                with urllib.request.urlopen(url, timeout=90) as response:
                    payload = json.loads(response.read())
                ok = (
                    payload.get(required_key) is not None
                    and payload.get(evidence_key) is not None
                    and isinstance(payload.get("checklist"), list)
                    and isinstance(payload.get("closurePct"), (int, float))
                )
            except Exception as exc:  # pragma: no cover - harness-level failure detail
                last_error = str(exc)
                ok = False
            if ok:
                break
            if attempt == 0:
                time.sleep(2)
        checks.append(
            Check(
                f"{name} investigation",
                bool(ok),
                f"closure={payload.get('closurePct')}%" if ok else last_error,
            )
        )
    return checks


def scenario_closure_drill() -> list[Check]:
    """Execute all four governed action chains and assert 100% closure.

    Uses service-layer calls with a separate approver identity: dev mode maps
    every HTTP request to the same principal, so in-browser self-approval is
    correctly refused. The surrounding rehearsal resets data before and after.
    """

    from odp_core.auth import Principal
    from odp_core.enums import ActorType, Role
    from odp_db.action_service import ActionService
    from odp_db.equipment_risk_service import EquipmentRiskService
    from odp_db.fulfillment_risk_service import FulfillmentRiskService
    from odp_db.quality_incident_service import QualityIncidentService
    from odp_db.supply_risk_service import SupplyRiskService

    pid = project_id()
    checks: list[Check] = []
    with SessionFor() as session:
        tid = session.execute(
            __import__("sqlalchemy").text("SELECT tenant_id FROM projects WHERE id = :pid"),
            {"pid": pid},
        ).scalar()
        requester = Principal(
            subject="rehearsal-operator",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.OWNER, Role.ADMIN}),
            tenant_id=tid,
        )
        approver = Principal(
            subject="rehearsal-approver",
            actor_type=ActorType.DEVELOPMENT,
            roles=frozenset({Role.ADMIN}),
            tenant_id=tid,
        )
        actions = ActionService(session)

        def approve_if_needed(execution: Any) -> None:
            if execution.status == "pending_approval":
                result = actions.approve_execution(
                    pid, execution.id, approver, comment="rehearsal approval"
                )
                assert result.status == "succeeded", result.status

        # S1 quality: QI-00001 -> defect -> batch -> work order.
        try:
            quality = QualityIncidentService(session)
            opened = actions.execute(
                pid,
                "OpenQualityIncident",
                {
                    "inspection": {"objectType": "QualityInspection", "primaryKey": "QI-00001"},
                    "defectId": "DEF-00001",
                    "severity": "critical",
                    "rootCauseCode": "D-FIT",
                    "ownerId": "EMP-00001",
                },
                requester,
                idempotency_key="rehearsal:q1:open",
            )
            assert opened.status == "succeeded"
            quarantined = actions.execute(
                pid,
                "QuarantineBatch",
                {
                    "batch": {"objectType": "Batch", "primaryKey": "BAT-00001"},
                    "reason": "rehearsal quality incident",
                },
                requester,
                idempotency_key="rehearsal:q1:quarantine",
            )
            approve_if_needed(quarantined)
            incident = quality.list_incidents(pid, requester)[0]
            reinspected = actions.execute(
                pid,
                "ReinspectBatch",
                {
                    "incidentId": incident["primaryKey"],
                    "batch": {"objectType": "Batch", "primaryKey": "BAT-00001"},
                    "result": "pass",
                    "sampleSize": 50,
                    "defectCount": 0,
                    "inspectorId": "EMP-00193",
                    "notes": "rehearsal reinspection passed",
                },
                requester,
                idempotency_key="rehearsal:q1:reinspect",
            )
            approve_if_needed(reinspected)
            actions.execute(
                pid,
                "CloseQualityIncident",
                {
                    "incident": {
                        "objectType": "QualityIncident",
                        "primaryKey": incident["primaryKey"],
                    },
                    "rootCauseCode": "D-FIT",
                    "resolutionNotes": "rehearsal closure",
                },
                requester,
                idempotency_key="rehearsal:q1:close",
            )
            closure = quality.investigate(pid, "QI-00001", requester)["closurePct"]
            checks.append(Check("S1 closure", closure == 100, f"closure={closure}%"))
        except Exception as exc:  # pragma: no cover - harness detail
            checks.append(Check("S1 closure", False, f"{exc}: {getattr(exc, 'details', None)}"[:400]))

        # S2 supply risk: PO-00005 needs a purchase approval before expediting.
        try:
            supply = SupplyRiskService(session)
            context = supply.investigate(pid, "PO-00005", requester)
            po_approval = actions.execute(
                pid,
                "ApprovePurchaseOrder",
                {
                    "purchaseOrder": {"objectType": "PurchaseOrder", "primaryKey": "PO-00005"},
                    "note": "rehearsal approval",
                },
                requester,
                idempotency_key="rehearsal:s2:po-approve",
            )
            approve_if_needed(po_approval)
            opened = actions.execute(
                pid,
                "OpenSupplyRiskIncident",
                {
                    "purchaseOrder": {"objectType": "PurchaseOrder", "primaryKey": "PO-00005"},
                    "supplierId": context["supplier"]["primaryKey"],
                    "materialId": context["materials"][0]["primaryKey"],
                    "delayedDays": context["delayDays"],
                    "severity": "high",
                    "rootCause": "rehearsal supplier delay",
                    "ownerId": "EMP-00288",
                    "impactAmount": context["purchaseOrder"]["data"].get("totalAmount"),
                },
                requester,
                idempotency_key="rehearsal:s2:open",
            )
            assert opened.status == "succeeded"
            incident = supply.list_incidents(pid, requester)[0]
            expedited = actions.execute(
                pid,
                "ExpeditePurchaseOrder",
                {
                    "purchaseOrder": {"objectType": "PurchaseOrder", "primaryKey": "PO-00005"},
                    "incidentId": incident["primaryKey"],
                    "expectedDate": "2026-12-20",
                    "reason": "rehearsal expedite",
                },
                requester,
                idempotency_key="rehearsal:s2:expedite",
            )
            approve_if_needed(expedited)
            actions.execute(
                pid,
                "CloseSupplyRiskIncident",
                {
                    "incident": {
                        "objectType": "SupplyRiskIncident",
                        "primaryKey": incident["primaryKey"],
                    },
                    "rootCause": "rehearsal supplier delay",
                    "responseNotes": "rehearsal closure",
                },
                requester,
                idempotency_key="rehearsal:s2:close",
            )
            closure = supply.investigate(pid, "PO-00005", requester)["closurePct"]
            checks.append(Check("S2 closure", closure == 100, f"closure={closure}%"))
        except Exception as exc:  # pragma: no cover - harness detail
            checks.append(Check("S2 closure", False, f"{exc}: {getattr(exc, 'details', None)}"[:400]))

        # S3 predictive maintenance: MCH-00001.
        try:
            equipment = EquipmentRiskService(session)
            detected = actions.execute(
                pid,
                "DetectEquipmentRisk",
                {
                    "machine": {"objectType": "Machine", "primaryKey": "MCH-00001"},
                    "riskLevel": "high",
                    "riskScore": 0.72,
                    "signalSummary": "rehearsal downtime signal",
                    "downtimeMinutes": 600,
                    "oeeBefore": 0.5,
                    "predictedFailureAt": "2026-12-20T00:00:00Z",
                    "ownerId": "EMP-00232",
                },
                requester,
                idempotency_key="rehearsal:s3:detect",
            )
            assert detected.status == "succeeded"
            risk = equipment.list_risks(pid, requester)[0]
            scheduled = actions.execute(
                pid,
                "SchedulePredictiveMaintenance",
                {
                    "risk": {"objectType": "EquipmentRisk", "primaryKey": risk["primaryKey"]},
                    "machineId": "MCH-00001",
                    "scheduledStart": "2026-12-15T00:00:00Z",
                    "technicianId": "EMP-00232",
                    "notes": "rehearsal predictive maintenance",
                },
                requester,
                idempotency_key="rehearsal:s3:schedule",
            )
            approve_if_needed(scheduled)
            order = equipment.investigate(pid, "MCH-00001", requester)["maintenanceOrder"]
            actions.execute(
                pid,
                "CompleteMaintenanceOrder",
                {
                    "maintenanceOrder": {
                        "objectType": "MaintenanceOrder",
                        "primaryKey": order["primaryKey"],
                    },
                    "resultNotes": "rehearsal maintenance complete",
                },
                requester,
                idempotency_key="rehearsal:s3:complete",
            )
            actions.execute(
                pid,
                "VerifyEquipmentRisk",
                {
                    "risk": {"objectType": "EquipmentRisk", "primaryKey": risk["primaryKey"]},
                    "oeeAfter": 0.72,
                    "verificationNotes": "rehearsal OEE verified",
                },
                requester,
                idempotency_key="rehearsal:s3:verify",
            )
            closure = equipment.investigate(pid, "MCH-00001", requester)["closurePct"]
            checks.append(Check("S3 closure", closure == 100, f"closure={closure}%"))
        except Exception as exc:  # pragma: no cover - harness detail
            checks.append(Check("S3 closure", False, f"{exc}: {getattr(exc, 'details', None)}"[:400]))

        # S4 fulfillment: SO-01992 has open production orders.
        try:
            fulfillment = FulfillmentRiskService(session)
            context = fulfillment.investigate(pid, "SO-01992", requester)
            detected = actions.execute(
                pid,
                "DetectFulfillmentRisk",
                {
                    "salesOrder": {"objectType": "SalesOrder", "primaryKey": "SO-01992"},
                    "customerId": context["customer"]["primaryKey"],
                    "promisedDate": "2026-11-19",
                    "projectedDate": "2026-12-08",
                    "delayDays": 19,
                    "riskLevel": "high",
                    "riskScore": 0.72,
                    "rootCause": "rehearsal production delay",
                    "ownerId": "EMP-00257",
                    "impactAmount": context["salesOrder"]["data"].get("totalAmount"),
                },
                requester,
                idempotency_key="rehearsal:s4:detect",
            )
            assert detected.status == "succeeded"
            risk = fulfillment.list_risks(pid, requester)[0]
            expedited = actions.execute(
                pid,
                "ExpediteProductionOrder",
                {
                    "productionOrder": {
                        "objectType": "ProductionOrder",
                        "primaryKey": context["productionOrders"][0]["primaryKey"],
                    },
                    "riskId": risk["primaryKey"],
                    "newEnd": "2026-11-25T00:00:00Z",
                    "reason": "rehearsal expedite",
                },
                requester,
                idempotency_key="rehearsal:s4:expedite",
            )
            approve_if_needed(expedited)
            actions.execute(
                pid,
                "ConfirmPromiseToCustomer",
                {
                    "risk": {"objectType": "FulfillmentRisk", "primaryKey": risk["primaryKey"]},
                    "newPromiseDate": "2026-11-25",
                    "message": "rehearsal promise update",
                },
                requester,
                idempotency_key="rehearsal:s4:promise",
            )
            actions.execute(
                pid,
                "CloseFulfillmentRisk",
                {
                    "risk": {"objectType": "FulfillmentRisk", "primaryKey": risk["primaryKey"]},
                    "rootCause": "rehearsal production delay",
                    "responseNotes": "rehearsal closure",
                },
                requester,
                idempotency_key="rehearsal:s4:close",
            )
            closure = fulfillment.investigate(pid, "SO-01992", requester)["closurePct"]
            checks.append(Check("S4 closure", closure == 100, f"closure={closure}%"))
        except Exception as exc:  # pragma: no cover - harness detail
            checks.append(Check("S4 closure", False, f"{exc}: {getattr(exc, 'details', None)}"[:400]))

    return checks


def project_id() -> uuid.UUID:
    from sqlalchemy import select

    from odp_db.models import Project, Tenant

    with SessionFor() as session:
        tenant = session.scalar(select(Tenant).where(Tenant.slug == TENANT_SLUG))
        assert tenant is not None
        project = session.scalar(
            select(Project).where(
                Project.tenant_id == tenant.id,
                Project.slug == PROJECT_SLUG,
            )
        )
        assert project is not None
        return project.id


def SessionFor():
    from odp_db.session import SessionLocal

    return SessionLocal()


def copilot_smoke() -> Check:
    """One streaming Copilot turn over the live API, asserting the frame order."""

    try:
        project = project_id()
    except Exception as exc:  # pragma: no cover - defensive
        return Check("copilot SSE smoke", ok=False, detail=f"project lookup failed: {exc}")

    def endpoint(path: str) -> str:
        return f"{API_BASE}/api/v1/projects/{project}/{path}"

    try:
        request = urllib.request.Request(
            endpoint("agent/threads"),
            data=json.dumps({"title": THREAD_TITLE}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        thread = json.load(urllib.request.urlopen(request, timeout=30))
        thread_id = thread["id"]
        stream_request = urllib.request.Request(
            endpoint(f"agent/threads/{thread_id}/messages/stream"),
            data=json.dumps({"content": COPILOT_PROMPT}).encode(),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        body = urllib.request.urlopen(stream_request, timeout=120).read().decode()
    except Exception as exc:  # pragma: no cover - defensive
        return Check("copilot SSE smoke", ok=False, detail=str(exc))

    blocks = [block for block in body.split("\n\n") if block.strip()]
    payload = []
    for block in blocks:
        for line in block.split("\n"):
            if line.startswith("data: "):
                payload.append(json.loads(line[len("data: ") :]))
    types = [str(frame.get("type")) for frame in payload]
    ok = valid_copilot_frame_order(types) and len(payload[-1].get("citations", [])) >= 1
    _cleanup_smoke_threads()
    detail = " -> ".join(types)
    if not ok:
        return Check("copilot SSE smoke", ok=False, detail=detail)
    return Check(
        "copilot SSE smoke",
        ok=True,
        detail=f"{detail} (citations={len(payload[-1].get('citations', []))})",
    )


def _cleanup_smoke_threads() -> None:
    from sqlalchemy import select

    from odp_db.models import AgentThread

    with SessionFor() as session:
        for thread in session.scalars(
            select(AgentThread).where(AgentThread.title == THREAD_TITLE)
        ).all():
            session.delete(thread)
        session.commit()


def _dev_principals(tenant_id: uuid.UUID):
    from odp_core.auth import Principal
    from odp_core.enums import ActorType, Role

    requester = Principal(
        subject="demo-requester",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    reviewer = Principal(
        subject="demo-human-reviewer",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        is_development=True,
    )
    return requester, reviewer


def tenant_id() -> uuid.UUID:
    from sqlalchemy import select

    from odp_db.models import Tenant

    with SessionFor() as session:
        tenant = session.scalar(select(Tenant).where(Tenant.slug == TENANT_SLUG))
        assert tenant is not None
        return tenant.id


def _context():
    from contextlib import contextmanager

    from sqlalchemy import select

    from odp_db.models import Project, Tenant

    @contextmanager
    def _manager():
        session = SessionFor()
        tenant = session.scalar(select(Tenant).where(Tenant.slug == TENANT_SLUG))
        assert tenant is not None
        project = session.scalar(
            select(Project).where(
                Project.tenant_id == tenant.id,
                Project.slug == PROJECT_SLUG,
            )
        )
        assert project is not None
        try:
            yield session, project, tenant
        finally:
            session.close()

    return _manager()


def _outbox_postgres_event(project_id: uuid.UUID):
    from sqlalchemy import select

    from odp_db.models import OutboxEvent

    with SessionFor() as session:
        event = session.scalar(
            select(OutboxEvent)
            .where(
                OutboxEvent.project_id == project_id,
                OutboxEvent.topic == "postgres.erp_production_order_release",
            )
            .order_by(OutboxEvent.created_at.desc())
            .limit(1)
        )
        assert event is not None
        session.expunge(event)
        return event


def _wait_outbox_status(project_id: uuid.UUID, event_id: uuid.UUID, statuses: set[str]) -> str:
    from sqlalchemy import select

    from odp_db.models import OutboxEvent

    deadline = time.monotonic() + DELIVERY_DEADLINE_SECONDS
    while time.monotonic() < deadline:
        with SessionFor() as session:
            status = session.scalar(select(OutboxEvent.status).where(OutboxEvent.id == event_id))
        if status in statuses:
            return str(status)
        time.sleep(1.0)
    return "timeout"


def _writeback_drill() -> list[Check]:
    from sqlalchemy import text as sql_text

    from odp_db.action_service import ActionService
    from odp_db.outbox_service import OutboxService

    checks: list[Check] = []
    checks.append(
        run_step(
            "writeback-fail inject",
            [sys.executable, "scripts/demo_scenarios.py", "writeback-fail"],
            expected="renamed",
        )
    )

    with _context() as (session, project_obj, tenant):
        service = ActionService(session)
        requester, _reviewer = _dev_principals(tenant.id)
        production_order = session.execute(
            sql_text(
                "select primary_key from objects "
                "where project_id=:p and object_type='ProductionOrder' and data->>'status'='planned' "
                "order by primary_key limit 1"
            ),
            {"p": project_obj.id},
        ).scalar_one()
        execution = service.execute(
            project_obj.id,
            "ReleaseProductionOrder",
            {"productionOrder": {"primaryKey": production_order}, "note": "d8 rehearsal"},
            requester,
            idempotency_key=f"d8-rehearsal-{uuid.uuid4().hex[:8]}",
        )
        session.commit()
        execution_id = (
            execution.id if isinstance(execution.id, uuid.UUID) else uuid.UUID(str(execution.id))
        )
    event = _outbox_postgres_event(project_obj.id)
    status = _wait_outbox_status(project_obj.id, event.id, {"dead", "succeeded", "failed"})
    checks.append(
        Check(
            "writeback delivery dead-letters while offline",
            status == "dead",
            f"outbox={status} order={production_order} execution={execution_id}",
        )
    )

    checks.append(
        run_step(
            "writeback-fix restore",
            [sys.executable, "scripts/demo_scenarios.py", "writeback-fix"],
            expected="restored",
        )
    )
    try:
        with SessionFor() as replay_session:
            requester, _reviewer = _dev_principals(tenant_id())
            replayed = OutboxService(replay_session).replay_event(
                project_obj.id, event.id, requester
            )
        replay_ok = replayed.status == "pending"
    except Exception as exc:  # pragma: no cover - harness-level failure detail
        checks.append(
            Check("dead event replayed", False, f"{exc}: status={status}")
        )
        return checks
    checks.append(Check("dead event replayed", replay_ok, f"status={replayed.status}"))

    status = _wait_outbox_status(project_obj.id, event.id, {"succeeded", "dead", "failed"})
    with SessionFor() as session:
        row = session.execute(
            sql_text(
                'select count(*) from "writeback"."erp_production_order_release" '
                "where production_order_id = :pk"
            ),
            {"pk": production_order},
        ).scalar_one()
    checks.append(
        Check(
            "replay delivers exactly once",
            status == "succeeded" and int(row) == 1,
            f"outbox={status} writebackRows={row}",
        )
    )
    return checks


def _pause_workers() -> list[int]:
    result = subprocess.run(["pgrep", "-f", "odp_worker"], capture_output=True, text=True)
    pids = [int(pid) for pid in result.stdout.split() if pid.strip().isdigit()]
    for pid in pids:
        os.kill(pid, signal.SIGSTOP)
    return pids


def _resume_workers(pids: list[int]) -> None:
    for pid in pids:
        with contextlib.suppress(ProcessLookupError):
            os.kill(pid, signal.SIGCONT)


def _outage_drill() -> list[Check]:
    """Pause the worker across a writeback enqueue, then prove consistency."""

    from sqlalchemy import text as sql_text

    from odp_db.action_service import ActionService

    checks: list[Check] = []
    pids = _pause_workers()
    try:
        if not pids:
            return [Check("outage drill", ok=False, detail="no odp_worker process found to pause")]

        with _context() as (session, project_obj, tenant):
            service = ActionService(session)
            requester, _reviewer = _dev_principals(tenant.id)
            production_order = session.execute(
                sql_text(
                    "select primary_key from objects "
                    "where project_id=:p and object_type='ProductionOrder' and data->>'status'='planned' "
                    "order by primary_key limit 1 offset 200"
                ),
                {"p": project_obj.id},
            ).scalar_one()
            service.execute(
                project_obj.id,
                "ReleaseProductionOrder",
                {
                    "productionOrder": {"primaryKey": production_order},
                    "note": "d8 outage rehearsal",
                },
                requester,
                idempotency_key=f"d8-outage-{uuid.uuid4().hex[:8]}",
            )
            session.commit()
        event_id = _outbox_postgres_event(project_obj.id).id
        time.sleep(5.0)  # give the (paused) poller a window it cannot exploit
        from sqlalchemy import select

        from odp_db.models import OutboxEvent

        with SessionFor() as session:
            paused_status = str(
                session.scalar(select(OutboxEvent.status).where(OutboxEvent.id == event_id))
            )
        checks.append(
            Check(
                "enqueue during outage stays pending",
                paused_status == "pending",
                f"order={production_order} outbox={paused_status} while worker paused",
            )
        )
    finally:
        _resume_workers(pids)

    status = _wait_outbox_status(project_obj.id, event_id, {"succeeded", "dead", "failed"})
    with SessionFor() as session:
        row = session.execute(
            sql_text(
                'select count(*) from "writeback"."erp_production_order_release" '
                "where production_order_id = :pk"
            ),
            {"pk": production_order},
        ).scalar_one()
    checks.append(
        Check(
            "resume delivers exactly-once after restart",
            status == "succeeded" and int(row) == 1,
            f"outbox={status} writebackRows={row}",
        )
    )
    return checks


def _approval_drill() -> list[Check]:
    from sqlalchemy import text as sql_text

    from odp_db.action_service import ActionService

    checks: list[Check] = []
    with _context() as (session, project_obj, tenant):
        service = ActionService(session)
        requester, reviewer = _dev_principals(tenant.id)
        purchase_order = session.execute(
            sql_text(
                "select primary_key from objects "
                "where project_id=:p and object_type='PurchaseOrder' and data->>'status'='pending_approval' "
                "order by primary_key limit 1"
            ),
            {"p": project_obj.id},
        ).scalar_one()
        execution = service.execute(
            project_obj.id,
            "ApprovePurchaseOrder",
            {"purchaseOrder": {"primaryKey": purchase_order}},
            requester,
            idempotency_key=f"d8-approval-{uuid.uuid4().hex[:8]}",
        )
        session.commit()
        execution_id = (
            execution.id if isinstance(execution.id, uuid.UUID) else uuid.UUID(str(execution.id))
        )
        pending_ok = execution.status == "pending_approval"
        checks.append(
            Check(
                "high-risk action enters pending approval",
                pending_ok,
                f"order={purchase_order} status={execution.status}",
            )
        )
        if pending_ok:
            view = service.reject_execution(
                project_obj.id,
                execution_id,
                reviewer,
                comment="rehearsal: rejection by human approver",
            )
            session.commit()
            checks.append(
                Check(
                    "human rejects the proposal",
                    view.status == "rejected",
                    f"status={view.status}",
                )
            )
    return checks


def demo_reset_step(name: str) -> Check:
    """Reset once, retrying after a transient DB/worker lock."""

    command = [sys.executable, "scripts/demo_reset.py", "--yes", "--json"]
    check = run_step(name, command)
    if check.ok:
        return check
    time.sleep(3)
    return run_step(f"{name} (retry)", command)


def rehearsal(round_number: int, *, outage: bool) -> RehearsalReport:
    report = RehearsalReport(round=round_number)
    report.checks.append(demo_reset_step(f"round {round_number}: demo-reset"))
    report.checks.extend(check_pages())
    report.checks.extend(check_scenario_investigations())
    report.checks.extend(scenario_closure_drill())
    report.checks.append(check_agent_eval())
    report.checks.append(copilot_smoke())
    report.checks.append(
        run_step(
            f"round {round_number}: sync-fail drill",
            [sys.executable, "scripts/demo_scenarios.py", "sync-fail", "--trigger"],
            expected="sync failed as intended",
        )
    )
    report.checks.append(
        run_step(
            f"round {round_number}: sync-fix drill",
            [sys.executable, "scripts/demo_scenarios.py", "sync-fix", "--trigger"],
            expected="status=succeeded",
        )
    )
    for check in _writeback_drill():
        report.checks.append(check)
    for check in _approval_drill():
        report.checks.append(check)
    if outage:
        for check in _outage_drill():
            report.checks.append(check)
    report.checks.append(
        run_step(
            f"round {round_number}: clean status",
            [sys.executable, "scripts/demo_scenarios.py", "status"],
            expected="dead outbox events: 0",
        )
    )
    report.checks.append(demo_reset_step(f"round {round_number}: end-of-round demo-reset"))
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--outage-exclusion", action="store_true", help="skip the outage drill")
    parser.add_argument("--json", action="store_true", help="print a machine-readable summary")
    args = parser.parse_args(argv)

    reports: list[RehearsalReport] = []
    for round_number in range(1, args.rounds + 1):
        reports.append(
            rehearsal(
                round_number,
                outage=round_number == 1 and not args.outage_exclusion,
            )
        )

    ok = all(report.ok for report in reports)
    summary: dict[str, Any] = {
        "rounds": [asdict(report) for report in reports],
        "ok": ok,
    }
    if args.json:
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        for report in reports:
            print(f"round {report.round}: {'OK' if report.ok else 'FAILED'}")
            for check in report.checks:
                print(f"  {'PASS' if check.ok else 'FAIL'} {check.name}: {check.detail}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
