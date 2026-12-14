"""Transactional outbox delivery, retry, dead-letter, and replay."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib import error as urlerror
from urllib import parse as urlparse
from urllib import request as urlrequest

from sqlalchemy import MetaData, Table, func, literal, select, text, update
from sqlalchemy.dialects.postgresql import insert as postgres_insert
from sqlalchemy.exc import OperationalError, SQLAlchemyError
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.duration import parse_duration_seconds
from odp_core.enums import BUILDER_ROLES, MEMBER_ROLES
from odp_core.ids import uuid7
from odp_core.settings import get_settings
from odp_db.connection_config import ConnectionConfigError, engine_for_connection
from odp_db.models import AuditEvent, Connection, OutboxEvent, Project
from odp_db.ontology_service import OntologyServiceError, ProjectNotFound
from odp_db.protocol_connectors import (
    PROTOCOL_TYPES,
    ProtocolConnectorError,
    adapter_for_connection,
)

OUTBOX_STATUSES = frozenset({"pending", "succeeded", "failed", "dead"})
_MAX_BACKOFF_SECONDS = 300.0
_MIN_RETRY_DELAY_SECONDS = 0.001
_MAX_RESPONSE_BYTES = 64 * 1024
WITHDRAWAL_SUFFIX = ".withdraw"
_POSTGRES_OPERATIONS = frozenset({"insert", "update", "upsert", "call"})
_IDENTIFIER = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]*$")


class OutboxServiceError(OntologyServiceError):
    """Base error raised by outbox operations."""

    code = "OUTBOX_ERROR"
    status_code = 400


class OutboxTenantNotFound(OutboxServiceError):
    code = "TENANT_NOT_FOUND"
    status_code = 404

    def __init__(self, tenant_id: uuid.UUID) -> None:
        super().__init__("tenant not found", details=[{"tenantId": str(tenant_id)}])


class OutboxEventNotFound(OutboxServiceError):
    code = "OUTBOX_EVENT_NOT_FOUND"
    status_code = 404

    def __init__(self, event_id: uuid.UUID) -> None:
        super().__init__(
            "outbox event not found",
            details=[{"outboxEventId": str(event_id)}],
        )


class OutboxReplayNotAllowed(OutboxServiceError):
    code = "OUTBOX_REPLAY_NOT_ALLOWED"
    status_code = 409

    def __init__(self, event_id: uuid.UUID, status: str) -> None:
        super().__init__(
            "only dead or failed outbox events can be replayed",
            details=[{"outboxEventId": str(event_id), "status": status}],
        )


class OutboxDeliveryError(RuntimeError):
    """One delivery attempt failed.

    ``retryable=False`` sends the event straight to the dead-letter state.
    ``response`` carries the external acknowledgement when the remote system
    answered with a non-2xx status.
    """

    def __init__(
        self,
        message: str,
        *,
        retryable: bool = True,
        response: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.response = response


@dataclass(frozen=True, slots=True)
class OutboxEventView:
    id: uuid.UUID
    project_id: uuid.UUID
    topic: str
    payload: dict[str, Any]
    status: str
    attempts: int
    available_at: datetime
    idempotency_key: str | None
    last_error: str | None
    processed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    delivery_response: dict[str, Any] | None = None
    delivery_duration_ms: int | None = None

    @classmethod
    def from_record(cls, record: OutboxEvent) -> OutboxEventView:
        return cls(
            id=record.id,
            project_id=record.project_id,
            topic=record.topic,
            payload=dict(record.payload),
            status=record.status,
            attempts=record.attempts,
            available_at=_require_utc(record.available_at),
            idempotency_key=record.idempotency_key,
            last_error=record.last_error,
            processed_at=_to_utc(record.processed_at),
            created_at=_require_utc(record.created_at),
            updated_at=_require_utc(record.updated_at),
            delivery_response=(
                dict(record.delivery_response)
                if isinstance(record.delivery_response, dict)
                else record.delivery_response
            ),
            delivery_duration_ms=record.delivery_duration_ms,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": str(self.id),
            "projectId": str(self.project_id),
            "topic": self.topic,
            "payload": dict(self.payload),
            "status": self.status,
            "attempts": self.attempts,
            "availableAt": _isoformat(self.available_at),
            "idempotencyKey": self.idempotency_key,
            "lastError": self.last_error,
            "processedAt": _isoformat(self.processed_at),
            "createdAt": _isoformat(self.created_at),
            "updatedAt": _isoformat(self.updated_at),
            "deliveryResponse": (
                dict(self.delivery_response)
                if isinstance(self.delivery_response, dict)
                else self.delivery_response
            ),
            "deliveryDurationMs": self.delivery_duration_ms,
        }


@dataclass(frozen=True, slots=True)
class OutboxEventPage:
    items: tuple[OutboxEventView, ...]
    total: int
    limit: int
    offset: int


@dataclass(frozen=True, slots=True)
class OutboxDeliveryBatch:
    scanned: int
    delivered: int
    retried: int
    dead: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "scanned": self.scanned,
            "delivered": self.delivered,
            "retried": self.retried,
            "dead": self.dead,
        }


def _to_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.astimezone(UTC) if value.tzinfo is not None else value.replace(tzinfo=UTC)


def _require_utc(value: datetime) -> datetime:
    resolved = _to_utc(value)
    assert resolved is not None
    return resolved


def _isoformat(value: datetime | None) -> str | None:
    resolved = _to_utc(value)
    return resolved.isoformat() if resolved is not None else None


def _elapsed_ms(started: float) -> int:
    return max(0, int(round((time.monotonic() - started) * 1000)))


def _project(session: Session, project_id: uuid.UUID, principal: Principal) -> Project:
    statement = select(Project).where(Project.id == project_id)
    if principal.tenant_id is not None:
        statement = statement.where(Project.tenant_id == principal.tenant_id)
    project = session.scalar(statement)
    if project is None:
        raise ProjectNotFound(project_id)
    return project


def _event(session: Session, project_id: uuid.UUID, event_id: uuid.UUID) -> OutboxEvent:
    event = session.scalar(
        select(OutboxEvent).where(
            OutboxEvent.id == event_id,
            OutboxEvent.project_id == project_id,
        )
    )
    if event is None:
        raise OutboxEventNotFound(event_id)
    return event


def _connection_for_event(
    session: Session,
    event: OutboxEvent,
) -> Connection | None:
    payload = event.payload if isinstance(event.payload, dict) else {}
    kind = str(payload.get("type") or "event")
    if kind not in {"postgres", *PROTOCOL_TYPES}:
        return None
    raw_id = payload.get("connectionId")
    if not isinstance(raw_id, str) or not raw_id:
        raise OutboxDeliveryError(
            f"{kind} side effect has no connectionId",
            retryable=False,
        )
    try:
        connection_id = uuid.UUID(raw_id)
    except ValueError as exc:
        raise OutboxDeliveryError(
            f"invalid {kind} connectionId: {raw_id}",
            retryable=False,
        ) from exc
    connection = session.get(Connection, connection_id)
    if connection is None or connection.project_id != event.project_id:
        raise OutboxDeliveryError(
            f"{kind} connection not found: {connection_id}",
            retryable=False,
        )
    expected = "postgresql" if kind == "postgres" else kind
    if connection.type != expected:
        raise OutboxDeliveryError(
            f"connection {connection.name!r} is {connection.type!r}, not {expected!r}",
            retryable=False,
        )
    return connection


def _max_attempts(event: OutboxEvent) -> int:
    payload = event.payload if isinstance(event.payload, dict) else {}
    retry = payload.get("retry")
    if isinstance(retry, dict):
        try:
            value = int(retry.get("maxAttempts") or 0)
        except (TypeError, ValueError):
            value = 0
        if value > 0:
            return min(value, 100)
    return get_settings().outbox_max_attempts


def _backoff_seconds(event: OutboxEvent) -> float:
    payload = event.payload if isinstance(event.payload, dict) else {}
    retry = payload.get("retry")
    configured: float | None = None
    if isinstance(retry, dict):
        configured = parse_duration_seconds(retry.get("backoff"))
    if configured is not None:
        return min(configured, _MAX_BACKOFF_SECONDS)
    base = float(get_settings().outbox_retry_base_seconds)
    return min(base * (2 ** max(0, event.attempts - 1)), _MAX_BACKOFF_SECONDS)


def _delivery_body(event: OutboxEvent) -> dict[str, Any]:
    payload = event.payload if isinstance(event.payload, dict) else {}
    inner = payload.get("payload")
    return {
        "eventId": str(event.id),
        "topic": event.topic,
        "idempotencyKey": event.idempotency_key or str(event.id),
        "payload": inner if isinstance(inner, dict) else {"value": inner},
    }


def _decode_body(raw: bytes) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return raw.decode("utf-8", errors="replace")


def _post_webhook(
    event: OutboxEvent,
    url: str,
    body: dict[str, Any],
) -> dict[str, Any]:
    encoded = json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "odp-outbox/0.1",
        "Idempotency-Key": event.idempotency_key or str(event.id),
        "X-ODP-Event-Id": str(event.id),
        "X-ODP-Topic": event.topic,
    }
    settings = get_settings()
    if settings.outbox_signing_secret:
        digest = hmac.new(
            settings.outbox_signing_secret.encode("utf-8"),
            encoded,
            hashlib.sha256,
        ).hexdigest()
        headers["X-ODP-Signature"] = f"sha256={digest}"
    request = urlrequest.Request(url, data=encoded, headers=headers, method="POST")
    try:
        with urlrequest.urlopen(request, timeout=settings.outbox_timeout_seconds) as response:
            status = int(response.status)
            raw = response.read(_MAX_RESPONSE_BYTES)
    except urlerror.HTTPError as exc:
        retryable = exc.code >= 500 or exc.code in {408, 429}
        raise OutboxDeliveryError(
            f"webhook returned HTTP {exc.code}",
            retryable=retryable,
            response={
                "kind": "webhook",
                "status": int(exc.code),
                "body": _decode_body(exc.read(_MAX_RESPONSE_BYTES)),
            },
        ) from exc
    except (urlerror.URLError, TimeoutError, OSError) as exc:
        raise OutboxDeliveryError(f"webhook request failed: {exc}") from exc
    decoded = _decode_body(raw)
    if not 200 <= status < 300:
        retryable = status >= 500 or status in {408, 429}
        raise OutboxDeliveryError(
            f"webhook returned HTTP {status}",
            retryable=retryable,
            response={"kind": "webhook", "status": status, "body": decoded},
        )
    return {"kind": "webhook", "status": status, "body": decoded}


def _postgres_identifier(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _IDENTIFIER.fullmatch(value):
        raise OutboxDeliveryError(
            f"invalid postgres {field}: {value!r}",
            retryable=False,
        )
    return value


def _quoted_identifier(value: str) -> str:
    return '"' + value.replace('"', '""') + '"'


def _postgres_values(payload: dict[str, Any], event: OutboxEvent) -> dict[str, Any]:
    raw = payload.get("values")
    if not isinstance(raw, dict) or not raw:
        raise OutboxDeliveryError(
            "postgres side effect has no values",
            retryable=False,
        )
    values = {str(name): value for name, value in raw.items()}
    for name in values:
        _postgres_identifier(name, "column")
    idempotency_column = payload.get("idempotencyColumn")
    if idempotency_column is not None:
        column = _postgres_identifier(idempotency_column, "idempotencyColumn")
        values[column] = event.idempotency_key or str(event.id)
    return values


def _postgres_keys(payload: dict[str, Any], values: dict[str, Any]) -> list[str]:
    raw = payload.get("keys")
    if raw is None:
        return []
    if not isinstance(raw, list) or not raw:
        raise OutboxDeliveryError(
            "postgres keys must be a non-empty array",
            retryable=False,
        )
    keys = [_postgres_identifier(key, "key") for key in raw]
    missing = [key for key in keys if key not in values]
    if missing:
        raise OutboxDeliveryError(
            f"postgres keys are missing from values: {', '.join(missing)}",
            retryable=False,
        )
    return keys


def _postgres_table(
    engine: Any,
    schema: str | None,
    name: str,
) -> Table:
    return Table(name, MetaData(), schema=schema, autoload_with=engine)


def _deliver_postgres(
    event: OutboxEvent,
    payload: dict[str, Any],
    connection: Connection,
) -> dict[str, Any]:
    operation = payload.get("operation")
    if not isinstance(operation, str) or operation not in _POSTGRES_OPERATIONS:
        raise OutboxDeliveryError(
            f"unsupported postgres operation: {operation!r}",
            retryable=False,
        )
    schema = payload.get("schema")
    schema_name = (
        _postgres_identifier(schema, "schema") if schema is not None else None
    )
    try:
        engine = engine_for_connection(connection)
    except ConnectionConfigError as exc:
        raise OutboxDeliveryError(str(exc), retryable=False) from exc

    try:
        statement: Any
        if operation == "call":
            procedure = _postgres_identifier(payload.get("procedure"), "procedure")
            arguments_raw = payload.get("arguments") or {}
            if not isinstance(arguments_raw, dict):
                raise OutboxDeliveryError(
                    "postgres arguments must be an object",
                    retryable=False,
                )
            arguments = {str(name): value for name, value in arguments_raw.items()}
            for name in arguments:
                _postgres_identifier(name, "argument")
            qualified = (
                f"{_quoted_identifier(schema_name)}."
                if schema_name is not None
                else ""
            ) + _quoted_identifier(procedure)
            placeholders = ", ".join(f":{name}" for name in arguments)
            statement = text(f"CALL {qualified}({placeholders})")
            with engine.begin() as db_connection:
                result = db_connection.execute(statement, arguments)
            return {
                "kind": "postgres",
                "operation": operation,
                "rowcount": max(0, int(result.rowcount or 0)),
            }

        table_name = _postgres_identifier(payload.get("table"), "table")
        values = _postgres_values(payload, event)
        keys = _postgres_keys(payload, values)
        table = _postgres_table(engine, schema_name, table_name)
        known_columns = set(table.c.keys())
        unknown = [name for name in values if name not in known_columns]
        if unknown:
            raise OutboxDeliveryError(
                f"postgres table {table_name!r} has no columns: {', '.join(unknown)}",
                retryable=False,
            )

        if operation == "insert":
            statement = postgres_insert(table).values(**values)
            if keys:
                statement = statement.on_conflict_do_nothing(index_elements=keys)
        elif operation == "upsert":
            if not keys:
                raise OutboxDeliveryError(
                    "postgres upsert requires keys",
                    retryable=False,
                )
            statement = postgres_insert(table).values(**values)
            updates = {name: value for name, value in values.items() if name not in keys}
            if updates:
                statement = statement.on_conflict_do_update(
                    index_elements=keys,
                    set_=updates,
                )
            else:
                statement = statement.on_conflict_do_nothing(index_elements=keys)
        else:
            if not keys:
                raise OutboxDeliveryError(
                    "postgres update requires keys",
                    retryable=False,
                )
            updates = {name: value for name, value in values.items() if name not in keys}
            if not updates:
                raise OutboxDeliveryError(
                    "postgres update has no non-key values",
                    retryable=False,
                )
            conditions = [table.c[key] == values[key] for key in keys]
            statement = update(table).where(*conditions).values(**updates)

        with engine.begin() as db_connection:
            if operation in {"insert", "upsert"}:
                result = db_connection.execute(statement.returning(literal(1)))
                rowcount = len(result.all())
            else:
                result = db_connection.execute(statement)
                rowcount = max(0, int(result.rowcount or 0))
        if operation == "update" and rowcount == 0:
            raise OutboxDeliveryError(
                "postgres update matched no rows",
                retryable=False,
            )
        return {
            "kind": "postgres",
            "operation": operation,
            "rowcount": rowcount,
        }
    except OutboxDeliveryError:
        raise
    except OperationalError as exc:
        raise OutboxDeliveryError(
            f"postgres delivery failed: {exc}",
            retryable=True,
        ) from exc
    except SQLAlchemyError as exc:
        raise OutboxDeliveryError(
            f"postgres delivery failed: {exc}",
            retryable=False,
        ) from exc
    finally:
        engine.dispose()


def _deliver_protocol(
    event: OutboxEvent,
    payload: dict[str, Any],
    connection: Connection,
) -> dict[str, Any]:
    operation = payload.get("operation")
    if operation not in {"insert", "update", "upsert"}:
        raise OutboxDeliveryError(
            f"unsupported protocol operation: {operation!r}", retryable=False
        )
    table = payload.get("table")
    if not isinstance(table, str) or not _IDENTIFIER.fullmatch(table):
        raise OutboxDeliveryError(f"invalid protocol table: {table!r}", retryable=False)
    values = payload.get("values")
    if not isinstance(values, dict) or not values:
        raise OutboxDeliveryError("protocol values must be a non-empty object", retryable=False)
    keys = payload.get("keys")
    if keys is not None and (
        not isinstance(keys, list)
        or not keys
        or not all(isinstance(key, str) and _IDENTIFIER.fullmatch(key) for key in keys)
    ):
        raise OutboxDeliveryError("protocol keys must be column names", retryable=False)
    if operation in {"update", "upsert"} and not keys:
        raise OutboxDeliveryError(f"protocol {operation} requires keys", retryable=False)
    adapter = adapter_for_connection(connection)
    try:
        changed = adapter.upsert(table, [values], keys=keys or [])
    except ProtocolConnectorError as exc:
        raise OutboxDeliveryError(f"protocol delivery failed: {exc}", retryable=True) from exc
    return {
        "kind": connection.type,
        "operation": operation,
        "table": table,
        "rowcount": changed,
    }


def deliver_event(
    event: OutboxEvent,
    *,
    connection: Connection | None = None,
) -> dict[str, Any]:
    """Deliver one outbox event and return adapter response metadata."""

    payload = event.payload if isinstance(event.payload, dict) else {}
    kind = str(payload.get("type") or "event")
    if kind in {"event", "notification"}:
        return {"kind": kind}
    if kind == "postgres":
        if connection is None:
            raise OutboxDeliveryError(
                "postgres side effect has no connection",
                retryable=False,
            )
        return _deliver_postgres(event, payload, connection)
    if kind in PROTOCOL_TYPES:
        if connection is None:
            raise OutboxDeliveryError(
                f"{kind} side effect has no connection",
                retryable=False,
            )
        return _deliver_protocol(event, payload, connection)
    if kind != "webhook":
        raise OutboxDeliveryError(
            f"unsupported outbox side effect type: {kind}",
            retryable=False,
        )
    url = payload.get("url")
    if not isinstance(url, str) or not url.strip():
        raise OutboxDeliveryError("webhook side effect has no url", retryable=False)
    target = url.strip()
    if target.startswith("mock://"):
        if "fail" in target:
            raise OutboxDeliveryError("mock webhook failure requested")
        return {"kind": "webhook", "status": 200, "mock": True}
    parsed = urlparse.urlparse(target)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise OutboxDeliveryError(
            f"webhook url must be http(s): {target}",
            retryable=False,
        )
    return _post_webhook(event, target, _delivery_body(event))


def emit_withdrawal_events(
    session: Session,
    project: Project,
    source_execution_id: uuid.UUID,
    source_result: dict[str, Any] | None,
    withdrawal_execution_id: uuid.UUID,
    *,
    reason: str | None = None,
) -> list[dict[str, Any]]:
    """Emit compensating withdrawal events for an execution's side effects.

    Each declared side effect gets one ``<topic>.withdraw`` event carrying the
    original event id. Idempotency keys make repeated compensation/revert calls
    safe; delivery failures follow the normal retry/DLQ/replay path.
    """

    side_effects = (source_result or {}).get("sideEffects") or []
    created: list[dict[str, Any]] = []
    for effect in side_effects:
        if not isinstance(effect, dict):
            continue
        original_id = effect.get("outboxEventId")
        if not isinstance(original_id, str):
            continue
        key = f"withdraw:{original_id}"
        existing = session.scalar(
            select(OutboxEvent.id).where(
                OutboxEvent.project_id == project.id,
                OutboxEvent.idempotency_key == key,
            )
        )
        if existing is not None:
            continue
        original_topic = str(effect.get("topic") or "action")
        event = OutboxEvent(
            id=uuid7(),
            tenant_id=project.tenant_id,
            project_id=project.id,
            topic=f"{original_topic}{WITHDRAWAL_SUFFIX}"[:120],
            payload={
                "op": "withdraw",
                "originalEventId": original_id,
                "originalTopic": original_topic,
                "sourceExecutionId": str(source_execution_id),
                "withdrawalExecutionId": str(withdrawal_execution_id),
                "reason": reason,
            },
            status="pending",
            idempotency_key=key,
        )
        session.add(event)
        created.append(
            {
                "originalEventId": original_id,
                "topic": event.topic,
                "idempotencyKey": key,
                "outboxEventId": str(event.id),
            }
        )
    if created:
        session.flush()
    return created


class OutboxService:
    """Project-scoped outbox inspection, delivery, and replay."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def list_events(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        status: str | None = None,
        topic: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> OutboxEventPage:
        require_role(principal, MEMBER_ROLES)
        project = _project(self.session, project_id, principal)
        filters = [OutboxEvent.project_id == project.id]
        if status is not None:
            if status not in OUTBOX_STATUSES:
                raise OutboxServiceError(
                    "unsupported outbox status",
                    details=[{"status": status}],
                )
            filters.append(OutboxEvent.status == status)
        if topic is not None:
            filters.append(OutboxEvent.topic == topic)
        total = int(
            self.session.scalar(select(func.count()).select_from(OutboxEvent).where(*filters)) or 0
        )
        rows = list(
            self.session.scalars(
                select(OutboxEvent)
                .where(*filters)
                .order_by(OutboxEvent.created_at.desc(), OutboxEvent.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        return OutboxEventPage(
            items=tuple(OutboxEventView.from_record(row) for row in rows),
            total=total,
            limit=limit,
            offset=offset,
        )

    def list_tenant_events(
        self,
        tenant_id: uuid.UUID,
        principal: Principal,
        *,
        project_id: uuid.UUID | None = None,
        status: str | None = None,
        topic: str | None = None,
        dlq: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> OutboxEventPage:
        """Tenant-wide outbox view for the integration health page."""

        require_role(principal, MEMBER_ROLES)
        if principal.tenant_id is not None and principal.tenant_id != tenant_id:
            raise OutboxTenantNotFound(tenant_id)
        filters = [Project.tenant_id == tenant_id]
        if project_id is not None:
            filters.append(OutboxEvent.project_id == project_id)
        if status is not None:
            if status not in OUTBOX_STATUSES:
                raise OutboxServiceError("unsupported outbox status", details=[{"status": status}])
            filters.append(OutboxEvent.status == status)
        if dlq:
            filters.append(OutboxEvent.status.in_(("dead", "failed")))
        if topic is not None:
            filters.append(OutboxEvent.topic == topic)
        statement = (
            select(OutboxEvent)
            .join(Project, OutboxEvent.project_id == Project.id)
            .where(*filters)
        )
        total = int(
            self.session.scalar(
                select(func.count()).select_from(statement.subquery())
            )
            or 0
        )
        rows = list(
            self.session.scalars(
                statement.order_by(OutboxEvent.created_at.desc(), OutboxEvent.id.desc())
                .limit(limit)
                .offset(offset)
            )
        )
        return OutboxEventPage(
            items=tuple(OutboxEventView.from_record(row) for row in rows),
            total=total,
            limit=limit,
            offset=offset,
        )

    def get_event(
        self,
        project_id: uuid.UUID,
        event_id: uuid.UUID,
        principal: Principal,
    ) -> OutboxEventView:
        require_role(principal, MEMBER_ROLES)
        project = _project(self.session, project_id, principal)
        return OutboxEventView.from_record(_event(self.session, project.id, event_id))

    def replay_event(
        self,
        project_id: uuid.UUID,
        event_id: uuid.UUID,
        principal: Principal,
    ) -> OutboxEventView:
        require_role(principal, BUILDER_ROLES)
        project = _project(self.session, project_id, principal)
        event = self.session.scalar(
            select(OutboxEvent)
            .where(
                OutboxEvent.id == event_id,
                OutboxEvent.project_id == project.id,
            )
            .with_for_update()
        )
        if event is None:
            raise OutboxEventNotFound(event_id)
        if event.status not in {"dead", "failed"}:
            raise OutboxReplayNotAllowed(event.id, event.status)
        event.status = "pending"
        event.attempts = 0
        event.available_at = datetime.now(UTC)
        event.processed_at = None
        event.last_error = None
        event.delivery_response = None
        event.delivery_duration_ms = None
        self.session.add(
            AuditEvent(
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=principal.actor_type.value,
                actor_id=principal.actor_id,
                event_type="outbox.replayed",
                resource_type="outbox_event",
                resource_id=str(event.id),
                after={"status": event.status, "topic": event.topic},
                event_metadata={"idempotencyKey": event.idempotency_key},
            )
        )
        self.session.commit()
        return OutboxEventView.from_record(event)

    def deliver_due(
        self,
        *,
        limit: int | None = None,
        now: datetime | None = None,
    ) -> OutboxDeliveryBatch:
        """Deliver pending events in order, applying retry and DLQ rules."""

        settings = get_settings()
        remaining = limit if limit is not None else settings.outbox_batch_size
        clock = now or datetime.now(UTC)
        delivered = 0
        retried = 0
        dead = 0
        while remaining > 0:
            event = self.session.scalar(
                select(OutboxEvent)
                .where(
                    OutboxEvent.status == "pending",
                    OutboxEvent.available_at <= clock,
                )
                .order_by(OutboxEvent.available_at.asc(), OutboxEvent.created_at.asc())
                .with_for_update(skip_locked=True)
                .limit(1)
            )
            if event is None:
                self.session.rollback()
                break
            remaining -= 1
            event.attempts += 1
            started = time.monotonic()
            try:
                connection = _connection_for_event(self.session, event)
                response = deliver_event(event, connection=connection)
            except OutboxDeliveryError as exc:
                event.last_error = exc.message[:2048]
                event.delivery_response = exc.response
                event.delivery_duration_ms = _elapsed_ms(started)
                if not exc.retryable or event.attempts >= _max_attempts(event):
                    event.status = "dead"
                    event.processed_at = clock
                    dead += 1
                else:
                    event.status = "pending"
                    event.available_at = clock + timedelta(
                        seconds=max(_backoff_seconds(event), _MIN_RETRY_DELAY_SECONDS)
                    )
                    retried += 1
                self.session.commit()
                continue
            except Exception as exc:  # defensive: adapter bugs are retryable
                event.last_error = str(exc)[:2048]
                event.delivery_response = None
                event.delivery_duration_ms = _elapsed_ms(started)
                if event.attempts >= _max_attempts(event):
                    event.status = "dead"
                    event.processed_at = clock
                    dead += 1
                else:
                    event.status = "pending"
                    event.available_at = clock + timedelta(
                        seconds=max(_backoff_seconds(event), _MIN_RETRY_DELAY_SECONDS)
                    )
                    retried += 1
                self.session.commit()
                continue
            event.status = "succeeded"
            event.last_error = None
            event.processed_at = clock
            event.delivery_response = response
            event.delivery_duration_ms = _elapsed_ms(started)
            self.session.commit()
            delivered += 1
        return OutboxDeliveryBatch(
            scanned=delivered + retried + dead,
            delivered=delivered,
            retried=retried,
            dead=dead,
        )


__all__ = [
    "OutboxDeliveryBatch",
    "OutboxDeliveryError",
    "OutboxEventNotFound",
    "OutboxEventPage",
    "OutboxEventView",
    "OutboxReplayNotAllowed",
    "OutboxService",
    "OutboxServiceError",
    "deliver_event",
]
