"""PostgreSQL-backed worker loop.

The queue is shared by all background work. CSV import and relationship
materialization handlers are registered here; outbox delivery and cleanup
handlers arrive with their respective milestones.
"""

from __future__ import annotations

import logging
import signal
import socket
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.logging import configure_logging
from odp_core.settings import get_settings
from odp_db.action_service import ActionService
from odp_db.audit_retention_service import sweep_audit_retention
from odp_db.automation_service import AutomationService
from odp_db.entity_resolution_service import EntityResolutionService
from odp_db.export_service import run_export_job
from odp_db.import_service import (
    materialize_links_job,
    purge_expired_job,
    run_import_job,
)
from odp_db.integration_service import IntegrationService, run_sync_job
from odp_db.models import JobQueue, Project
from odp_db.outbox_service import OutboxService
from odp_db.semantic_index_jobs import (
    SEMANTIC_INDEX_OBJECT_JOB,
    SEMANTIC_REINDEX_JOB,
    job_payload,
    object_job_payload,
)
from odp_db.session import SessionLocal
from odp_db.support_grant_service import expire_due_support_grants
from odp_db.webhook_service import WebhookService

logger = logging.getLogger(__name__)

def run_semantic_reindex_job(payload: dict[str, Any]) -> None:
    """Rebuild one object type's embedding index from its current state."""

    from odp_db.embedding_service import SemanticSearchService

    project_id, object_type = job_payload(payload)
    with SessionLocal() as session:
        project = session.get(Project, project_id)
        if project is None:
            return
        principal = Principal(
            subject="system:semantic-index",
            actor_type=ActorType.SYSTEM,
            roles=frozenset({Role.OWNER}),
            tenant_id=project.tenant_id,
            is_development=True,
        )
        SemanticSearchService(session).reindex_object_type(project_id, object_type, principal)
    logger.info("semantic_index.rebuilt", extra={"projectId": str(project_id), "objectType": object_type})


def run_semantic_index_object_job(payload: dict[str, Any]) -> None:
    """Refresh one object's embedding from its current state."""

    from odp_db.embedding_service import SemanticSearchService

    project_id, object_type, primary_key = object_job_payload(payload)
    with SessionLocal() as session:
        project = session.get(Project, project_id)
        if project is None:
            return
        principal = Principal(
            subject="system:semantic-index",
            actor_type=ActorType.SYSTEM,
            roles=frozenset({Role.OWNER}),
            tenant_id=project.tenant_id,
            is_development=True,
        )
        result = SemanticSearchService(session).index_object(
            project_id, object_type, primary_key, principal
        )
    logger.info("semantic_index.object_updated", extra=result)


Handler = Callable[[dict[str, Any]], None]
HANDLERS: dict[str, Handler] = {
    "import_csv": run_import_job,
    "materialize_links": materialize_links_job,
    "purge_expired": purge_expired_job,
    "sync_mapping": run_sync_job,
    "export_project": run_export_job,
    "export_tenant": run_export_job,
    SEMANTIC_REINDEX_JOB: run_semantic_reindex_job,
    SEMANTIC_INDEX_OBJECT_JOB: run_semantic_index_object_job,
}


def _worker_id() -> str:
    settings = get_settings()
    return f"{settings.worker_id}:{socket.gethostname()}"


def _utcnow() -> datetime:
    return datetime.now(UTC)


def _claim_job(session: Session) -> JobQueue | None:
    statement = (
        select(JobQueue)
        .where(
            JobQueue.status == "pending",
            JobQueue.available_at <= func.now(),
        )
        .order_by(JobQueue.available_at)
        .with_for_update(skip_locked=True)
        .limit(1)
    )
    job = session.scalar(statement)
    if job is None:
        return None

    job.status = "running"
    job.locked_by = _worker_id()
    job.locked_at = _utcnow()
    session.commit()
    return job


def deliver_outbox() -> None:
    """Deliver one batch of due outbox events. Errors are retried later."""

    with SessionLocal() as session:
        batch = OutboxService(session).deliver_due()
    if batch.scanned:
        logger.info(
            "outbox.delivered",
            extra={
                "scanned": batch.scanned,
                "delivered": batch.delivered,
                "retried": batch.retried,
                "dead": batch.dead,
            },
        )


def sweep_expired_approvals() -> None:
    """Auto-cancel approvals whose timeout window elapsed (§9.57)."""

    with SessionLocal() as session:
        cancelled = ActionService(session).cancel_expired_approvals()
    if cancelled:
        logger.info(
            "approval.expired_cancelled",
            extra={"count": len(cancelled)},
        )


def sweep_approval_sla() -> None:
    """Send pre-timeout reminders/escalations for pending approvals (P1-1b)."""

    with SessionLocal() as session:
        result = ActionService(session).sweep_approval_sla()
    if result.reminded or result.escalated:
        logger.info(
            "approval.sla_notices",
            extra={
                "reminded": len(result.reminded),
                "escalated": len(result.escalated),
            },
        )


def sweep_expired_support_grants() -> None:
    """Auto-expire support grants past their expiry (PRD §5.14, §9.58)."""
    with SessionLocal() as session:
        expired = expire_due_support_grants(session)
        session.commit()
    if expired:
        logger.info(
            "support_grant.expired",
            extra={"count": expired},
        )


def deliver_webhooks() -> None:
    """Fan out new outbox events to subscriptions and post due deliveries."""

    with SessionLocal() as session:
        service = WebhookService(session)
        created = service.fan_out_events()
        session.commit()
        succeeded, failed = service.deliver_pending()
        session.commit()
    if created or succeeded or failed:
        logger.info(
            "webhook.delivered",
            extra={"created": created, "succeeded": succeeded, "failed": failed},
        )


def process_one() -> bool:
    """Process at most one job. Return True when a job was claimed."""

    settings = get_settings()

    with SessionLocal() as session:
        job = _claim_job(session)
        if job is None:
            return False

        logger.info(
            "job.claimed",
            extra={"job_id": str(job.id), "job_type": job.type, "attempt": job.attempts},
        )

        try:
            handler = HANDLERS.get(job.type)
            if handler is None:
                raise LookupError(f"no handler registered for job type {job.type!r}")
            handler(job.payload)
        except Exception as exc:
            job.attempts += 1
            job.locked_by = None
            job.locked_at = None
            if job.attempts >= settings.worker_max_attempts:
                job.status = "dead"
                job.completed_at = _utcnow()
            else:
                job.status = "pending"
                backoff = min(2**job.attempts, 300)
                job.available_at = _utcnow() + timedelta(seconds=backoff)

            logger.exception(
                "job.failed",
                extra={
                    "job_id": str(job.id),
                    "job_type": job.type,
                    "attempt": job.attempts,
                    "error": str(exc),
                },
            )
            try:
                session.commit()
            except Exception:  # a demo reset may delete the job mid-flight
                session.rollback()
                logger.warning("job.row_gone", extra={"job_id": str(job.id)})
            return True

        job.status = "succeeded"
        job.completed_at = _utcnow()
        job.locked_by = None
        job.locked_at = None
        try:
            session.commit()
        except Exception:  # a demo reset may delete the job mid-flight
            session.rollback()
            logger.warning("job.row_gone", extra={"job_id": str(job.id)})
            return True

        logger.info("job.succeeded", extra={"job_id": str(job.id), "job_type": job.type})
        return True


def _auto_resolve_entities(session: Session) -> dict[str, int]:
    """Run opt-in source-priority survivorship for active projects."""

    projects = session.scalars(select(Project).where(Project.status == "active")).all()
    total = 0
    rules = 0
    for project in projects:
        principal = Principal(
            subject="system:entity-resolution",
            actor_type=ActorType.SYSTEM,
            roles=frozenset({Role.OWNER}),
            tenant_id=project.tenant_id,
            is_development=True,
        )
        service = EntityResolutionService(session)
        try:
            for rule in service.list_rules(project.id, principal):
                if rule.get("autoMerge") is not True:
                    continue
                rules += 1
                total += int(
                    service.auto_merge(project.id, str(rule.get("apiName")), principal).get(
                        "merged", 0
                    )
                )
        except Exception:
            logger.exception("entity_resolution.auto_merge_error")
            session.rollback()
    return {"projects": len(projects), "rules": rules, "merged": total}


def run_forever() -> None:
    settings = get_settings()
    stop = False

    def handle_signal(signum: int, _frame: object) -> None:
        nonlocal stop
        logger.info("worker.shutdown", extra={"signal": signum})
        stop = True

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    logger.info(
        "worker.started",
        extra={
            "worker_id": _worker_id(),
            "poll_interval": settings.worker_poll_interval,
            "schedule_interval": settings.sync_schedule_interval,
            "approval_sweep_interval": settings.approval_sweep_interval,
        },
    )

    next_schedule_tick = 0.0
    next_approval_tick = 0.0
    while not stop:
        now = time.monotonic()
        if now >= next_approval_tick:
            next_approval_tick = now + settings.approval_sweep_interval
            try:
                sweep_approval_sla()
                sweep_expired_approvals()
                sweep_expired_support_grants()
                swept = sweep_audit_retention()
                if swept["deleted"]:
                    logger.info("audit.retention_swept", extra=swept)
                with SessionLocal() as automation_session:
                    automated = AutomationService(automation_session).run_all()
                    resolved = _auto_resolve_entities(automation_session)
                if automated["triggered"]:
                    logger.info("automation.swept", extra=automated)
                if resolved["merged"]:
                    logger.info("entity_resolution.auto_merged", extra=resolved)
            except Exception:
                logger.exception("approval.sweep_error")
        if now >= next_schedule_tick:
            next_schedule_tick = now + settings.sync_schedule_interval
            try:
                with SessionLocal() as session:
                    queued = IntegrationService(session).schedule_due()
                if queued:
                    logger.info("sync.scheduled", extra={"jobs": len(queued)})
            except Exception:
                logger.exception("sync.schedule_error")

        try:
            deliver_outbox()
        except Exception:
            logger.exception("outbox.delivery_error")
        try:
            deliver_webhooks()
        except Exception:
            logger.exception("webhook.delivery_error")

        try:
            worked = process_one()
        except Exception:
            logger.exception("worker.loop_error")
            worked = False

        if not worked:
            time.sleep(settings.worker_poll_interval)

    logger.info("worker.stopped", extra={"worker_id": _worker_id()})


def run() -> None:
    settings = get_settings()
    configure_logging(settings.service_name, settings.log_level)
    run_forever()


if __name__ == "__main__":
    run()
