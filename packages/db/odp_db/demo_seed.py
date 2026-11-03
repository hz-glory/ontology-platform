"""One-click import for the deterministic manufacturing demo.

The importer consumes the four generated CSV source trees and the declarative
mapping file, then creates CSV connections, datasets, object mappings, and
synchronized objects for a dedicated demo project. It is safe to re-run: existing
connections, datasets, and mappings are reused, and successful mappings are not
synchronized again unless ``refresh=True``.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.demo_mapping import (
    DEFAULT_MAPPING_FILE,
    DemoMappingConfig,
    SourceSpec,
    TableSpec,
    load_demo_mapping,
)
from odp_db.integration_service import (
    ConnectionView,
    DatasetView,
    IntegrationService,
    MappingInvalid,
    ObjectMappingView,
    SyncRunView,
)
from odp_db.models import (
    Connection,
    Dataset,
    DatasetColumn,
    ObjectLink,
    ObjectMapping,
    ObjectRecord,
    OutboxEvent,
    Project,
    SyncRun,
    Tenant,
)
from odp_db.ontology_service import DraftNotFound, OntologyService
from odp_db.seed import SeedResult, seed_demo

DEFAULT_TENANT_SLUG = "acme"
DEFAULT_TENANT_NAME = "Acme"
DEFAULT_PROJECT_SLUG = "manufacturing-demo"
DEFAULT_PROJECT_NAME = "Discrete Manufacturing Demo"
DEFAULT_DATA_DIR = Path("demo-data/manufacturing")
DEFAULT_WRITEBACK_CONNECTION = "erp-writeback"
WRITEBACK_SCHEMA = "writeback"
WRITEBACK_TABLE = "erp_production_order_release"


class DemoSeedError(RuntimeError):
    """The demo import could not be completed."""


@dataclass(frozen=True, slots=True)
class ManufacturingSeedResult:
    tenant_slug: str
    project_slug: str
    ontology_version: int
    created_ontology: bool
    connections: int
    datasets: int
    mappings: int
    synced: int
    skipped_syncs: int
    objects: int
    links: int
    trace: dict[str, str]
    discarded_events: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "tenantSlug": self.tenant_slug,
            "projectSlug": self.project_slug,
            "ontologyVersion": self.ontology_version,
            "createdOntology": self.created_ontology,
            "connections": self.connections,
            "datasets": self.datasets,
            "mappings": self.mappings,
            "synced": self.synced,
            "skippedSyncs": self.skipped_syncs,
            "objects": self.objects,
            "links": self.links,
            "trace": dict(self.trace),
            "discardedEvents": self.discarded_events,
        }


@dataclass(frozen=True, slots=True)
class _ProjectContext:
    tenant: Tenant
    project: Project


def _project_context(
    session: Session,
    *,
    tenant_slug: str,
    project_slug: str,
) -> _ProjectContext:
    tenant = session.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
    if tenant is None:
        raise DemoSeedError(f"tenant not found after seed: {tenant_slug}")
    project = session.scalar(
        select(Project).where(
            Project.tenant_id == tenant.id,
            Project.slug == project_slug,
        )
    )
    if project is None:
        raise DemoSeedError(f"project not found after seed: {project_slug}")
    return _ProjectContext(tenant=tenant, project=project)


def _ensure_connection(
    service: IntegrationService,
    session: Session,
    project: Project,
    source: SourceSpec,
    source_dir: Path,
    principal: Principal,
) -> tuple[ConnectionView, bool]:
    base_path = (source_dir / source.base_path).resolve()
    if not base_path.is_dir():
        raise DemoSeedError(
            f"source directory is missing: {base_path}; run `make demo-data` first"
        )
    config = {"basePath": str(base_path), "testPath": source.tables[0].file}
    existing = session.scalar(
        select(Connection).where(
            Connection.project_id == project.id,
            Connection.name == source.connection_name,
        )
    )
    created = existing is None
    if existing is None:
        view = service.create_connection(
            project.id,
            name=source.connection_name,
            type="csv",
            config=config,
            secret_ref=None,
            principal=principal,
        )
    else:
        if existing.type != "csv":
            raise DemoSeedError(
                f"connection {source.connection_name!r} exists with type {existing.type!r}"
            )
        existing.config_json = config
        existing.status = "untested"
        existing.last_error = None
        session.commit()
        view = ConnectionView.from_record(existing)
    service.test_connection(project.id, view.id, principal)
    return service.get_connection(project.id, view.id, principal), created


def _discard_pending_sync_events(
    session: Session,
    project_id: uuid.UUID,
) -> int:
    """Drop undelivered per-row sync change events.

    Bulk import emits one ``object.synced`` outbox row per object. Nothing
    consumes those change events, and a full demo import would leave hundreds
    of thousands of them queued ahead of real side effects (writebacks,
    webhooks), delaying delivery for hours. Real action side effects are never
    touched; only the demo project's pending sync feed is discarded.
    """

    result = session.execute(
        delete(OutboxEvent).where(
            OutboxEvent.project_id == project_id,
            OutboxEvent.topic == "object.synced",
            OutboxEvent.status == "pending",
        )
    )
    session.commit()
    return int(getattr(result, "rowcount", 0) or 0)


def _ensure_writeback_target(session: Session) -> str:
    """Create the demo ERP writeback table and return its DSN."""

    session.execute(text(f'CREATE SCHEMA IF NOT EXISTS "{WRITEBACK_SCHEMA}"'))
    session.execute(
        text(
            f'CREATE TABLE IF NOT EXISTS "{WRITEBACK_SCHEMA}"."{WRITEBACK_TABLE}" ('
            "production_order_id text PRIMARY KEY, "
            "product_id text, "
            "status text NOT NULL, "
            "released_at timestamptz, "
            "idempotency_key text NOT NULL"
            ")"
        )
    )
    session.commit()
    bind = session.get_bind()
    engine = bind if isinstance(bind, Engine) else bind.engine
    return engine.url.render_as_string(hide_password=False)


def _ensure_writeback_connection(
    service: IntegrationService,
    session: Session,
    project: Project,
    dsn: str,
    principal: Principal,
) -> ConnectionView:
    """Create or refresh the demo PostgreSQL writeback connection."""

    config = {"dsn": dsn}
    existing = session.scalar(
        select(Connection).where(
            Connection.project_id == project.id,
            Connection.name == DEFAULT_WRITEBACK_CONNECTION,
        )
    )
    if existing is None:
        view = service.create_connection(
            project.id,
            name=DEFAULT_WRITEBACK_CONNECTION,
            type="postgresql",
            config=config,
            secret_ref=None,
            principal=principal,
        )
    else:
        if existing.type != "postgresql":
            raise DemoSeedError(
                f"connection {DEFAULT_WRITEBACK_CONNECTION!r} exists with type "
                f"{existing.type!r}"
            )
        existing.config_json = config
        existing.status = "untested"
        existing.last_error = None
        session.commit()
        view = ConnectionView.from_record(existing)
    return service.test_connection(project.id, view.id, principal)


def _ensure_dataset(
    service: IntegrationService,
    session: Session,
    project: Project,
    connection: ConnectionView,
    table: TableSpec,
    principal: Principal,
    *,
    refresh: bool,
) -> tuple[DatasetView, bool]:
    existing = session.scalar(
        select(Dataset).where(
            Dataset.project_id == project.id,
            Dataset.name == table.dataset_name,
        )
    )
    created = existing is None
    if existing is None:
        view = service.create_dataset(
            project.id,
            connection_id=connection.id,
            name=table.dataset_name,
            kind="file",
            physical_ref=table.file,
            config={},
            principal=principal,
        )
    else:
        if existing.connection_id != connection.id or existing.physical_ref != table.file:
            existing.connection_id = connection.id
            existing.physical_ref = table.file
            existing.status = "active"
            existing.last_error = None
            session.commit()
        view = service.get_dataset(project.id, existing.id, principal)
    columns = session.scalar(
        select(func.count())
        .select_from(DatasetColumn)
        .where(DatasetColumn.dataset_id == view.id)
    )
    if refresh or not columns:
        view = service.profile_dataset(project.id, view.id, principal)
    return view, created


def _ensure_mapping(
    service: IntegrationService,
    session: Session,
    project: Project,
    dataset_id: uuid.UUID,
    table: TableSpec,
    principal: Principal,
) -> tuple[ObjectMappingView, bool]:
    payload = {
        "name": f"{table.object_type} demo sync",
        "objectType": table.object_type,
        "datasetId": str(dataset_id),
        "mode": "full",
        "keyColumn": table.key_column,
        "batchSize": 2000,
        "conflictPolicy": "source_wins",
        "properties": [item.to_payload() for item in table.properties],
        "links": [item.to_payload() for item in table.links],
    }
    existing = session.scalar(
        select(ObjectMapping).where(
            ObjectMapping.project_id == project.id,
            ObjectMapping.object_type == table.object_type,
        )
    )
    try:
        if existing is None:
            return service.create_mapping(project.id, payload, principal), True
        return service.update_mapping(existing.id, payload, principal), False
    except MappingInvalid as exc:
        raise DemoSeedError(
            f"mapping {table.object_type} is invalid: {exc.issues}"
        ) from exc


def _last_run_succeeded(session: Session, mapping: ObjectMapping) -> bool:
    if mapping.last_run_id is None:
        return False
    run = session.get(SyncRun, mapping.last_run_id)
    return run is not None and run.status == "succeeded"


def _sync_mapping(
    service: IntegrationService,
    mapping_id: uuid.UUID,
    principal: Principal,
    *,
    max_rows: int | None,
) -> SyncRunView:
    run = service.sync_mapping(
        mapping_id,
        principal,
        max_rows=max_rows or 100_000,
    )
    if run.status != "succeeded":
        raise DemoSeedError(
            f"mapping {mapping_id} finished with status {run.status}: "
            f"stats={run.stats} error={run.error}"
        )
    return run


def _object(
    session: Session,
    project_id: uuid.UUID,
    object_type: str,
    primary_key: str,
) -> ObjectRecord:
    record = session.scalar(
        select(ObjectRecord).where(
            ObjectRecord.project_id == project_id,
            ObjectRecord.object_type == object_type,
            ObjectRecord.primary_key == primary_key,
            ObjectRecord.deleted_at.is_(None),
        )
    )
    if record is None:
        raise DemoSeedError(f"trace object is missing: {object_type}/{primary_key}")
    return record


def _link_exists(
    session: Session,
    project_id: uuid.UUID,
    link_type: str,
    from_object_id: uuid.UUID,
    to_object_id: uuid.UUID,
) -> bool:
    return (
        session.scalar(
            select(ObjectLink.id).where(
                ObjectLink.project_id == project_id,
                ObjectLink.link_type == link_type,
                ObjectLink.from_object_id == from_object_id,
                ObjectLink.to_object_id == to_object_id,
            )
        )
        is not None
    )


def _require_link(
    session: Session,
    project_id: uuid.UUID,
    link_type: str,
    source: ObjectRecord,
    target: ObjectRecord,
) -> None:
    if not _link_exists(session, project_id, link_type, source.id, target.id):
        raise DemoSeedError(
            f"trace link is missing: {link_type} "
            f"{source.object_type}/{source.primary_key} -> "
            f"{target.object_type}/{target.primary_key}"
        )


def verify_trace(session: Session, project_id: uuid.UUID) -> dict[str, str]:
    """Verify the customer-to-qualification chain and return its primary keys."""

    customer = _object(session, project_id, "Customer", "CUS-00001")
    sales_order = _object(session, project_id, "SalesOrder", "SO-00001")
    sales_line = _object(session, project_id, "SalesOrderLine", "SOL-00001")
    production_order = _object(session, project_id, "ProductionOrder", "PRO-00001")
    work_order = _object(session, project_id, "WorkOrder", "WO-00001")
    work_center = _object(session, project_id, "WorkCenter", "WC-00001")
    machine = _object(session, project_id, "Machine", "MCH-00001")
    batch = _object(session, project_id, "Batch", "BAT-00001")
    inspection = _object(session, project_id, "QualityInspection", "QI-00001")
    defect = _object(session, project_id, "Defect", "DEF-00001")
    employee = _object(session, project_id, "Employee", "EMP-00001")
    employee_skill = _object(session, project_id, "EmployeeSkill", "ESK-00001")
    certification = _object(session, project_id, "Certification", "CERT-00001")
    skill = _object(session, project_id, "Skill", "SKL-01")
    shift = _object(session, project_id, "Shift", "SHF-SH-A")

    report = session.scalar(
        select(ObjectRecord).where(
            ObjectRecord.project_id == project_id,
            ObjectRecord.object_type == "ProductionReport",
            ObjectRecord.data["workOrderId"].astext == "WO-00001",
            ObjectRecord.deleted_at.is_(None),
        )
    )
    if report is None:
        raise DemoSeedError("trace object is missing: ProductionReport for WO-00001")

    _require_link(session, project_id, "SalesOrderCustomer", sales_order, customer)
    _require_link(
        session,
        project_id,
        "SalesOrderProductionOrders",
        sales_order,
        production_order,
    )
    _require_link(
        session,
        project_id,
        "ProductionOrderWorkOrders",
        production_order,
        work_order,
    )
    _require_link(session, project_id, "WorkOrderWorkCenter", work_order, work_center)
    _require_link(
        session,
        project_id,
        "WorkOrderProductionReports",
        work_order,
        report,
    )
    _require_link(session, project_id, "ProductionReportMachine", report, machine)
    _require_link(session, project_id, "WorkOrderBatches", work_order, batch)
    _require_link(
        session,
        project_id,
        "BatchQualityInspections",
        batch,
        inspection,
    )
    _require_link(
        session,
        project_id,
        "WorkOrderQualityInspections",
        work_order,
        inspection,
    )
    _require_link(
        session,
        project_id,
        "QualityInspectionDefects",
        inspection,
        defect,
    )
    _require_link(session, project_id, "DefectOwner", defect, employee)
    _require_link(session, project_id, "EmployeeSkills", employee, employee_skill)
    _require_link(
        session,
        project_id,
        "EmployeeSkillSkill",
        employee_skill,
        skill,
    )
    _require_link(
        session,
        project_id,
        "EmployeeCertifications",
        employee,
        certification,
    )
    _require_link(
        session,
        project_id,
        "CertificationSkill",
        certification,
        skill,
    )
    _require_link(session, project_id, "EmployeeShift", employee, shift)

    return {
        "customerId": customer.primary_key,
        "salesOrderId": sales_order.primary_key,
        "salesOrderLineId": sales_line.primary_key,
        "productionOrderId": production_order.primary_key,
        "workOrderId": work_order.primary_key,
        "workCenterId": work_center.primary_key,
        "machineId": machine.primary_key,
        "productionReportId": report.primary_key,
        "batchId": batch.primary_key,
        "qualityInspectionId": inspection.primary_key,
        "defectId": defect.primary_key,
        "employeeId": employee.primary_key,
        "employeeSkillId": employee_skill.primary_key,
        "skillId": skill.primary_key,
        "certificationId": certification.primary_key,
        "shiftId": shift.primary_key,
    }


def seed_manufacturing_demo(
    session: Session,
    *,
    data_dir: Path | str = DEFAULT_DATA_DIR,
    mapping_file: Path | str | None = None,
    tenant_slug: str = DEFAULT_TENANT_SLUG,
    tenant_name: str = DEFAULT_TENANT_NAME,
    project_slug: str = DEFAULT_PROJECT_SLUG,
    project_name: str = DEFAULT_PROJECT_NAME,
    max_rows: int | None = None,
    refresh: bool = False,
    refresh_ontology: bool = False,
) -> ManufacturingSeedResult:
    """Create the demo project and import all generated manufacturing sources."""

    config: DemoMappingConfig = load_demo_mapping(
        mapping_file if mapping_file is not None else DEFAULT_MAPPING_FILE
    )
    source_root = Path(data_dir).resolve()
    if not (source_root / "manifest.json").is_file():
        raise DemoSeedError(
            f"demo data is missing at {source_root}; run `make demo-data` first"
        )

    seed_result: SeedResult = seed_demo(
        session,
        tenant_slug=tenant_slug,
        tenant_name=tenant_name,
        project_slug=project_slug,
        project_name=project_name,
        template=config.template,
    )
    context = _project_context(
        session,
        tenant_slug=tenant_slug,
        project_slug=project_slug,
    )
    principal = Principal(
        subject="manufacturing-demo-seed",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=context.tenant.id,
        display_name="Manufacturing Demo Seed",
    )
    if refresh_ontology and not seed_result.created_ontology:
        ontology = OntologyService(session)
        try:
            current_draft = ontology.get_draft(context.project.id, principal)
            expected_revision = current_draft.revision
        except DraftNotFound:
            expected_revision = None
        install = ontology.install_template(
            context.project.id,
            config.template,
            principal,
            expected_revision=expected_revision,
            on_conflict="skip",
            replace_existing=True,
        )
        published = ontology.publish(
            context.project.id,
            install.draft.revision,
            principal,
        )
        seed_result = SeedResult(
            tenant_slug=seed_result.tenant_slug,
            project_slug=seed_result.project_slug,
            ontology_version=published.published.version,
            created_ontology=False,
            template_warnings=seed_result.template_warnings,
        )
    integration = IntegrationService(session)

    connections: dict[str, ConnectionView] = {}
    for source in config.sources:
        connection_view, _created = _ensure_connection(
            integration,
            session,
            context.project,
            source,
            source_root,
            principal,
        )
        connections[source.key] = connection_view

    _ensure_writeback_connection(
        integration,
        session,
        context.project,
        _ensure_writeback_target(session),
        principal,
    )

    datasets: dict[str, DatasetView] = {}
    for source in config.sources:
        for table in source.tables:
            dataset_view, _created = _ensure_dataset(
                integration,
                session,
                context.project,
                connections[source.key],
                table,
                principal,
                refresh=refresh,
            )
            datasets[table.object_type] = dataset_view

    for _source, table in config.tables_in_sync_order():
        _ensure_mapping(
            integration,
            session,
            context.project,
            datasets[table.object_type].id,
            table,
            principal,
        )

    synced = 0
    skipped = 0
    for _source, table in config.tables_in_sync_order():
        mapping_record = session.scalar(
            select(ObjectMapping).where(
                ObjectMapping.project_id == context.project.id,
                ObjectMapping.object_type == table.object_type,
            )
        )
        if mapping_record is None:
            raise DemoSeedError(f"mapping not found: {table.object_type}")
        if not refresh and _last_run_succeeded(session, mapping_record):
            skipped += 1
            continue
        _sync_mapping(
            integration,
            mapping_record.id,
            principal,
            max_rows=max_rows,
        )
        synced += 1

    discarded_events = _discard_pending_sync_events(session, context.project.id)

    integration.rematerialize_links(
        context.project.id,
        principal,
    )
    trace = verify_trace(session, context.project.id)

    object_count = session.scalar(
        select(func.count())
        .select_from(ObjectRecord)
        .where(
            ObjectRecord.project_id == context.project.id,
            ObjectRecord.deleted_at.is_(None),
        )
    )
    link_count = session.scalar(
        select(func.count())
        .select_from(ObjectLink)
        .where(ObjectLink.project_id == context.project.id)
    )
    mapping_count = session.scalar(
        select(func.count())
        .select_from(ObjectMapping)
        .where(ObjectMapping.project_id == context.project.id)
    )
    dataset_count = session.scalar(
        select(func.count())
        .select_from(Dataset)
        .where(Dataset.project_id == context.project.id)
    )
    connection_count = session.scalar(
        select(func.count())
        .select_from(Connection)
        .where(Connection.project_id == context.project.id)
    )

    return ManufacturingSeedResult(
        tenant_slug=tenant_slug,
        project_slug=project_slug,
        ontology_version=seed_result.ontology_version,
        created_ontology=seed_result.created_ontology,
        connections=int(connection_count or 0),
        datasets=int(dataset_count or 0),
        mappings=int(mapping_count or 0),
        synced=synced,
        skipped_syncs=skipped,
        objects=int(object_count or 0),
        links=int(link_count or 0),
        trace=trace,
        discarded_events=discarded_events,
    )


__all__ = [
    "DEFAULT_DATA_DIR",
    "DEFAULT_PROJECT_SLUG",
    "DEFAULT_TENANT_SLUG",
    "DEFAULT_WRITEBACK_CONNECTION",
    "WRITEBACK_SCHEMA",
    "WRITEBACK_TABLE",
    "DemoSeedError",
    "ManufacturingSeedResult",
    "seed_manufacturing_demo",
    "verify_trace",
]
