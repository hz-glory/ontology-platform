"""Core tables: tenants, projects, jobs, ontology versions, and audit events."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    PrimaryKeyConstraint,
    String,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from odp_core.enums import ActionApprovalStatus, ActionExecutionStatus, OntologyVersionStatus
from odp_core.ids import uuid7
from odp_db.base import Base, TimestampMixin


class Tenant(TimestampMixin, Base):
    __tablename__ = "tenants"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    slug: Mapped[str] = mapped_column(String(63), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="active", server_default="active"
    )

    projects: Mapped[list[Project]] = relationship(
        back_populates="tenant", cascade="all, delete-orphan"
    )


class Project(TimestampMixin, Base):
    __tablename__ = "projects"
    __table_args__ = (UniqueConstraint("tenant_id", "slug", name="uq_projects_tenant_slug"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    slug: Mapped[str] = mapped_column(String(63), nullable=False)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default="active", server_default="active"
    )

    tenant: Mapped[Tenant] = relationship(back_populates="projects")
    ontology_versions: Mapped[list[OntologyVersion]] = relationship(
        back_populates="project", cascade="all, delete-orphan"
    )


class JobQueue(Base):
    __tablename__ = "job_queue"
    __table_args__ = (
        Index(
            "ix_job_queue_pending",
            "status",
            "available_at",
            postgresql_where=text("status = 'pending'"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    type: Mapped[str] = mapped_column(String(80), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending", server_default="pending"
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    locked_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class OntologyVersion(TimestampMixin, Base):
    """One immutable published version, or the project's single editable draft."""

    __tablename__ = "ontology_versions"
    __table_args__ = (
        CheckConstraint("version >= 1", name="ck_ontology_versions_version_positive"),
        CheckConstraint("revision >= 1", name="ck_ontology_versions_revision_positive"),
        CheckConstraint(
            "status IN ('draft', 'published', 'archived')",
            name="ck_ontology_versions_status",
        ),
        UniqueConstraint("project_id", "version", name="uq_ontology_versions_project_version"),
        Index(
            "uq_ontology_versions_project_draft",
            "project_id",
            unique=True,
            postgresql_where=text("status = 'draft'"),
        ),
        Index("ix_ontology_versions_project_status", "project_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default=OntologyVersionStatus.DRAFT.value,
        server_default=OntologyVersionStatus.DRAFT.value,
    )
    schema_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    change_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped[Project] = relationship(back_populates="ontology_versions")
    tenant: Mapped[Tenant] = relationship()
    object_types: Mapped[list[ObjectTypeIndex]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )
    link_types: Mapped[list[LinkTypeIndex]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )
    action_types: Mapped[list[ActionTypeIndex]] = relationship(
        back_populates="version", cascade="all, delete-orphan"
    )


class ObjectTypeIndex(Base):
    """Query index derived from a published ontology version."""

    __tablename__ = "object_types_index"
    __table_args__ = (PrimaryKeyConstraint("version_id", "api_name", name="pk_object_types_index"),)

    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ontology_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    api_name: Mapped[str] = mapped_column(String(100), nullable=False)
    primary_key: Mapped[str] = mapped_column(String(100), nullable=False)
    title_key: Mapped[str] = mapped_column(String(100), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    version: Mapped[OntologyVersion] = relationship(back_populates="object_types")


class LinkTypeIndex(Base):
    """Query index derived from a published ontology version."""

    __tablename__ = "link_types_index"
    __table_args__ = (PrimaryKeyConstraint("version_id", "api_name", name="pk_link_types_index"),)

    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ontology_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    api_name: Mapped[str] = mapped_column(String(100), nullable=False)
    from_type: Mapped[str] = mapped_column(String(100), nullable=False)
    to_type: Mapped[str] = mapped_column(String(100), nullable=False)
    cardinality: Mapped[str] = mapped_column(String(32), nullable=False)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    version: Mapped[OntologyVersion] = relationship(back_populates="link_types")


class ActionTypeIndex(Base):
    """Query index derived from a published ontology version."""

    __tablename__ = "action_types_index"
    __table_args__ = (PrimaryKeyConstraint("version_id", "api_name", name="pk_action_types_index"),)

    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("ontology_versions.id", ondelete="CASCADE"),
        nullable=False,
    )
    api_name: Mapped[str] = mapped_column(String(100), nullable=False)
    target_object_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    config_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)

    version: Mapped[OntologyVersion] = relationship(back_populates="action_types")


class ObjectRecord(TimestampMixin, Base):
    """A tenant/project object instance."""

    __tablename__ = "objects"
    __table_args__ = (
        CheckConstraint("revision >= 1", name="ck_objects_revision_positive"),
        Index("ix_objects_tenant_project_type", "tenant_id", "project_id", "object_type"),
        Index(
            "ix_objects_project_type_updated",
            "project_id",
            "object_type",
            "updated_at",
        ),
        Index(
            "uq_objects_active_primary_key",
            "project_id",
            "object_type",
            "primary_key",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
        Index("ix_objects_data_gin", "data", postgresql_using="gin"),
        Index(
            "ix_objects_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    object_type: Mapped[str] = mapped_column(String(100), nullable=False)
    primary_key: Mapped[str] = mapped_column(String(255), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    revision: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    project: Mapped[Project] = relationship()
    tenant: Mapped[Tenant] = relationship()


class ObjectLink(TimestampMixin, Base):
    """A directed relationship instance between two objects."""

    __tablename__ = "object_links"
    __table_args__ = (
        UniqueConstraint(
            "project_id",
            "link_type",
            "from_object_id",
            "to_object_id",
            name="uq_object_links_edge",
        ),
        Index(
            "ix_object_links_from",
            "tenant_id",
            "project_id",
            "link_type",
            "from_object_id",
        ),
        Index(
            "ix_object_links_to",
            "tenant_id",
            "project_id",
            "link_type",
            "to_object_id",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    link_type: Mapped[str] = mapped_column(String(100), nullable=False)
    from_object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("objects.id", ondelete="CASCADE"),
        nullable=False,
    )
    to_object_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("objects.id", ondelete="CASCADE"),
        nullable=False,
    )

    from_object: Mapped[ObjectRecord] = relationship(foreign_keys=[from_object_id])
    to_object: Mapped[ObjectRecord] = relationship(foreign_keys=[to_object_id])


class ImportJob(TimestampMixin, Base):
    """A queued or completed CSV import task."""

    __tablename__ = "import_jobs"
    __table_args__ = (
        CheckConstraint(
            "status IN ('queued', 'running', 'succeeded', 'partial', 'failed', 'cancelled')",
            name="ck_import_jobs_status",
        ),
        CheckConstraint("mode IN ('insert', 'upsert')", name="ck_import_jobs_mode"),
        CheckConstraint("file_size >= 0", name="ck_import_jobs_file_size"),
        CheckConstraint("row_count >= 0", name="ck_import_jobs_row_count"),
        Index(
            "ix_import_jobs_tenant_project_created",
            "tenant_id",
            "project_id",
            "created_at",
        ),
        Index("ix_import_jobs_project_status", "project_id", "status"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    object_type: Mapped[str] = mapped_column(String(100), nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="queued", server_default="queued"
    )
    mode: Mapped[str] = mapped_column(
        String(16), nullable=False, default="insert", server_default="insert"
    )
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)
    file_size: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    mapping: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    options: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    stats: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    queue_job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("job_queue.id", ondelete="SET NULL"),
        nullable=True,
    )
    requested_by_subject: Mapped[str | None] = mapped_column(String(255), nullable=True)
    requested_by_actor_type: Mapped[str | None] = mapped_column(String(32), nullable=True)
    requested_by_actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), nullable=True
    )
    cancel_requested_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    file_purged_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    error: Mapped[str | None] = mapped_column(String(2048), nullable=True)


class ImportJobError(TimestampMixin, Base):
    """One row-level import error from the original CSV file."""

    __tablename__ = "import_job_errors"
    __table_args__ = (
        CheckConstraint("row_number >= 1", name="ck_import_job_errors_row_positive"),
        Index(
            "ix_import_job_errors_job_row",
            "import_job_id",
            "row_number",
            "id",
        ),
        Index("ix_import_job_errors_project", "project_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    import_job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("import_jobs.id", ondelete="CASCADE"),
        nullable=False,
    )
    row_number: Mapped[int] = mapped_column(Integer, nullable=False)
    line_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    column_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    property_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    code: Mapped[str] = mapped_column(String(80), nullable=False)
    message: Mapped[str] = mapped_column(String(1024), nullable=False)
    raw_value: Mapped[str | None] = mapped_column(String(4096), nullable=True)


class IdempotencyKey(TimestampMixin, Base):
    """Completed write keyed by the client's Idempotency-Key header."""

    __tablename__ = "idempotency_keys"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "project_id",
            "action_type",
            "idempotency_key",
            name="uq_idempotency_keys_scope",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    action_type: Mapped[str] = mapped_column(String(160), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    response_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(255), nullable=True)


class OutboxEvent(TimestampMixin, Base):
    """Transactional event written in the same commit as the business change."""

    __tablename__ = "outbox_events"
    __table_args__ = (
        UniqueConstraint(
            "tenant_id",
            "project_id",
            "idempotency_key",
            name="uq_outbox_events_idempotency",
        ),
        Index("ix_outbox_events_pending", "status", "available_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    topic: Mapped[str] = mapped_column(String(120), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default="pending", server_default="pending"
    )
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    available_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    idempotency_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    processed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ActionExecution(TimestampMixin, Base):
    """One business-action invocation, including approval and failure outcomes."""

    __tablename__ = "action_executions"
    __table_args__ = (
        CheckConstraint(
            "status IN ("
            "'pending', 'running', 'succeeded', 'failed', "
            "'pending_approval', 'approved', 'rejected', 'cancelled'"
            ")",
            name="ck_action_executions_status",
        ),
        CheckConstraint("action_version >= 1", name="ck_action_executions_version_positive"),
        UniqueConstraint(
            "tenant_id",
            "project_id",
            "action_type",
            "idempotency_key",
            name="uq_action_executions_idempotency",
        ),
        Index(
            "ix_action_executions_tenant_project_created",
            "tenant_id",
            "project_id",
            "created_at",
        ),
        Index(
            "ix_action_executions_project_type_status",
            "project_id",
            "action_type",
            "status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    action_type: Mapped[str] = mapped_column(String(160), nullable=False)
    action_version: Mapped[int] = mapped_column(Integer, nullable=False)
    action_config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(
        String(32), nullable=False, default=ActionExecutionStatus.PENDING.value,
        server_default=ActionExecutionStatus.PENDING.value,
    )
    idempotency_key: Mapped[str] = mapped_column(String(255), nullable=False)
    request_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    target_object_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    target_object_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("objects.id", ondelete="SET NULL"),
        nullable=True,
    )
    target_primary_key: Mapped[str | None] = mapped_column(String(255), nullable=True)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    actor_subject: Mapped[str] = mapped_column(String(255), nullable=False)
    input: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    error: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    audit_event_ids: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ActionApproval(TimestampMixin, Base):
    """Approval branch snapshot for a single execution."""

    __tablename__ = "action_approvals"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'approved', 'rejected', 'cancelled')",
            name="ck_action_approvals_status",
        ),
        CheckConstraint("quorum >= 1", name="ck_action_approvals_quorum_positive"),
        CheckConstraint("approval_count >= 0", name="ck_action_approvals_count_non_negative"),
        UniqueConstraint("execution_id", name="uq_action_approvals_execution"),
        Index(
            "ix_action_approvals_tenant_project_status",
            "tenant_id",
            "project_id",
            "status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    execution_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("action_executions.id", ondelete="CASCADE"),
        nullable=False,
    )
    status: Mapped[str] = mapped_column(
        String(24), nullable=False, default=ActionApprovalStatus.PENDING.value,
        server_default=ActionApprovalStatus.PENDING.value,
    )
    required_roles: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    required_groups: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    quorum: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    approval_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    timeout: Mapped[str | None] = mapped_column(String(32), nullable=True)
    requested_by_subject: Mapped[str] = mapped_column(String(255), nullable=False)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class ActionApprovalVote(Base):
    """One approve/reject decision on an approval."""

    __tablename__ = "action_approval_votes"
    __table_args__ = (
        CheckConstraint(
            "decision IN ('approve', 'reject')",
            name="ck_action_approval_votes_decision",
        ),
        UniqueConstraint("approval_id", "voter_subject", name="uq_action_approval_votes_voter"),
        Index("ix_action_approval_votes_approval", "approval_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("projects.id", ondelete="CASCADE"),
        nullable=False,
    )
    approval_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("action_approvals.id", ondelete="CASCADE"),
        nullable=False,
    )
    voter_actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    voter_actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    voter_subject: Mapped[str] = mapped_column(String(255), nullable=False)
    decision: Mapped[str] = mapped_column(String(16), nullable=False)
    comment: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )


class AuditEvent(Base):
    """Append-only tenant audit event.

    ``project_id`` intentionally has no foreign key: audit rows must survive a
    project deletion. The migration adds a trigger that rejects UPDATE/DELETE.
    """

    __tablename__ = "audit_events"
    __table_args__ = (
        CheckConstraint(
            "actor_type IN ('user', 'api_key', 'fde_support', 'system', 'development')",
            name="ck_audit_events_actor_type",
        ),
        Index(
            "ix_audit_events_tenant_project_created",
            "tenant_id",
            "project_id",
            "created_at",
        ),
        Index("ix_audit_events_tenant_created", "tenant_id", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid7)
    tenant_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("tenants.id", ondelete="CASCADE"),
        nullable=False,
    )
    project_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    actor_type: Mapped[str] = mapped_column(String(32), nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    before: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    after: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    event_metadata: Mapped[dict[str, Any] | None] = mapped_column("metadata", JSONB, nullable=True)
    ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str | None] = mapped_column(String(512), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )

    tenant: Mapped[Tenant] = relationship()
