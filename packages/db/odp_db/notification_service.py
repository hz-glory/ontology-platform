"""In-app notifications (P0-5).

Approval to-dos and results, action failures, and sync failures become rows in
``notifications``. The service keeps recipient resolution next to the event
writers so action/approval services only describe what happened, not who should
care.

Visibility rules:

* a development principal sees every notification in the tenant (dev demo has
  no real members and must still show the bell badge);
* a real principal sees notifications addressed to their user id plus
  tenant-wide rows (``user_id IS NULL``) produced for system actors;
* a member of another tenant receives the uniform 404 used by the rest of the
  tenant API.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, or_, select, update
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import (
    BUILDER_ROLES,
    MANAGER_ROLES,
    OPERATOR_ROLES,
    ActorType,
)
from odp_db.approval_delegation_service import active_delegations, delegate_user_ids
from odp_db.models import (
    ActionApproval,
    ActionExecution,
    Group,
    GroupMember,
    Membership,
    Notification,
    Project,
    SyncRun,
    Tenant,
    User,
)
from odp_db.tenant_service import TenantNotFound

KIND_APPROVAL_PENDING = "approval.pending"
KIND_APPROVAL_APPROVED = "approval.approved"
KIND_APPROVAL_REJECTED = "approval.rejected"
KIND_APPROVAL_CANCELLED = "approval.cancelled"
KIND_APPROVAL_REMINDER = "approval.reminder"
KIND_APPROVAL_ESCALATED = "approval.escalated"
KIND_ACTION_FAILED = "action.failed"
KIND_SYNC_FAILED = "sync.failed"

NOTIFICATION_KINDS = (
    KIND_APPROVAL_PENDING,
    KIND_APPROVAL_APPROVED,
    KIND_APPROVAL_REJECTED,
    KIND_APPROVAL_CANCELLED,
    KIND_APPROVAL_REMINDER,
    KIND_APPROVAL_ESCALATED,
    KIND_ACTION_FAILED,
    KIND_SYNC_FAILED,
)


class NotificationServiceError(Exception):
    """Base error raised by the notification service."""

    code = "NOTIFICATION_ERROR"
    status_code = 400

    def __init__(
        self,
        message: str,
        *,
        details: list[dict[str, Any]] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class NotificationNotFound(NotificationServiceError):
    code = "NOTIFICATION_NOT_FOUND"
    status_code = 404


@dataclass(frozen=True, slots=True)
class NotificationView:
    id: uuid.UUID
    tenant_id: uuid.UUID
    project_id: uuid.UUID | None
    user_id: uuid.UUID | None
    kind: str
    title: str
    body: str | None
    resource_type: str | None
    resource_id: str | None
    link_path: str | None
    event_metadata: dict[str, Any]
    read_at: datetime | None
    created_at: datetime

    @classmethod
    def from_record(cls, record: Notification) -> NotificationView:
        return cls(
            id=record.id,
            tenant_id=record.tenant_id,
            project_id=record.project_id,
            user_id=record.user_id,
            kind=record.kind,
            title=record.title,
            body=record.body,
            resource_type=record.resource_type,
            resource_id=record.resource_id,
            link_path=record.link_path,
            event_metadata=record.event_metadata or {},
            read_at=record.read_at,
            created_at=record.created_at,
        )


@dataclass(frozen=True, slots=True)
class NotificationPage:
    items: tuple[NotificationView, ...]
    total: int
    unread: int
    limit: int
    offset: int


# ----------------------------------------------------------------------
# Event writers (called inside the owning transaction)
# ----------------------------------------------------------------------


def add_notification(
    session: Session,
    *,
    tenant_id: uuid.UUID,
    project_id: uuid.UUID | None,
    user_id: uuid.UUID | None,
    kind: str,
    title: str,
    body: str | None = None,
    resource_type: str | None = None,
    resource_id: str | None = None,
    link_path: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> Notification:
    """Stage one notification row; the caller owns commit/rollback."""

    record = Notification(
        tenant_id=tenant_id,
        project_id=project_id,
        user_id=user_id,
        kind=kind,
        title=title,
        body=body,
        resource_type=resource_type,
        resource_id=resource_id,
        link_path=link_path,
        event_metadata=metadata or {},
    )
    session.add(record)
    return record


def approval_recipient_user_ids(
    session: Session,
    approval: ActionApproval,
) -> list[uuid.UUID]:
    """Active members who can decide this approval.

    Mirrors ``ActionService._can_approve``: owner/admin always qualify, other
    operator+ members qualify through ``requiredRoles``/``requiredGroups``, and
    an approval with no requirement is open to every operator+ member.
    """

    rows = session.execute(
        select(Membership.user_id, Membership.role, User.email)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.tenant_id == approval.tenant_id,
            Membership.status == "active",
            User.status == "active",
            Membership.role.in_(sorted(role.value for role in OPERATOR_ROLES)),
        )
    ).all()
    group_rows = session.execute(
        select(GroupMember.user_id, Group.name)
        .join(Group, Group.id == GroupMember.group_id)
        .where(Group.tenant_id == approval.tenant_id)
    ).all()
    groups: dict[uuid.UUID, set[str]] = {}
    for user_id, name in group_rows:
        groups.setdefault(user_id, set()).add(name)

    required_roles = set(approval.required_roles or ())
    required_groups = set(approval.required_groups or ())
    required_users = set(approval.required_users or ())
    manager_roles = {role.value for role in MANAGER_ROLES}

    recipients: list[uuid.UUID] = []
    for user_id, role, email in rows:
        if email == approval.requested_by_subject:
            continue
        if (
            role in manager_roles
            or (not required_roles and not required_groups and not required_users)
            or role in required_roles
            or (groups.get(user_id, set()) & required_groups)
            or email in required_users
        ):
            recipients.append(user_id)

    # Expand each eligible approver to their current delegates (one hop). A
    # delegate only inherits decision authority, never tenant membership.
    mapped = delegate_user_ids(session, approval.tenant_id, set(recipients))
    requester_id = session.scalar(
        select(User.id).where(User.email == approval.requested_by_subject)
    )
    expanded: list[uuid.UUID] = []
    seen: set[uuid.UUID] = set()
    for user_id in [*recipients, *(target for targets in mapped.values() for target in targets)]:
        if user_id in seen or user_id == requester_id:
            continue
        seen.add(user_id)
        expanded.append(user_id)
    return expanded


def approval_escalation_recipient_user_ids(
    session: Session,
    approval: ActionApproval,
) -> list[uuid.UUID]:
    """Active tenant owners/admins who receive escalation notices."""

    rows = session.execute(
        select(Membership.user_id, User.email)
        .join(User, User.id == Membership.user_id)
        .where(
            Membership.tenant_id == approval.tenant_id,
            Membership.status == "active",
            User.status == "active",
            Membership.role.in_(sorted(role.value for role in MANAGER_ROLES)),
        )
    ).all()
    return [
        user_id
        for user_id, email in rows
        if email and email != approval.requested_by_subject
    ]


def _approval_stage_name(approval: ActionApproval, index: int) -> str:
    stages = approval.stages or []
    if 0 <= index < len(stages):
        return str(stages[index].get("name") or f"第 {index + 1} 级")
    return f"第 {index + 1} 级"


def _project_link(session: Session, project: Project, suffix: str) -> str | None:
    tenant = session.get(Tenant, project.tenant_id)
    if tenant is None:
        return None
    from odp_db.tenant_domain_service import verified_domain

    base = verified_domain(session, project.tenant_id)
    path = f"/w/{tenant.slug}/p/{project.slug}/{suffix}"
    return f"{base}{path}" if base else path


def _requester_recipients(execution: ActionExecution) -> list[uuid.UUID | None]:
    if execution.actor_type == ActorType.USER.value and execution.actor_id is not None:
        return [execution.actor_id]
    # API keys and system actors have no inbox; keep the row tenant-wide so the
    # event is still visible instead of silently disappearing.
    return [None]


def notify_approval_pending(
    session: Session,
    project: Project,
    execution: ActionExecution,
    approval: ActionApproval,
) -> None:
    recipients = approval_recipient_user_ids(session, approval)
    link = _project_link(session, project, "ontology/actions/approvals")
    stages = approval.stages or []
    stage_count = len(stages) or 1
    stage_index = approval.current_stage
    stage_name = _approval_stage_name(approval, stage_index)
    stage_label = f"第 {stage_index + 1}/{stage_count} 级 · {stage_name}"
    title = (
        f"待审批：{execution.action_type}"
        if stage_count == 1
        else f"待审批（第 {stage_index + 1}/{stage_count} 级）：{execution.action_type}"
    )
    body = (
        f"{approval.requested_by_subject} 提交了 {execution.action_type}，"
        f"需要 {approval.quorum} 人审批。"
        + (f" 当前 {stage_label}。" if stage_count > 1 else "")
    )
    metadata = {
        "actionType": execution.action_type,
        "actionVersion": execution.action_version,
        "executionId": str(execution.id),
        "quorum": approval.quorum,
        "riskTier": approval.risk_tier,
        "requiredRoles": list(approval.required_roles or ()),
        "requiredGroups": list(approval.required_groups or ()),
        "requiredUsers": list(approval.required_users or ()),
        "stageIndex": stage_index,
        "stageName": stage_name,
        "stageCount": stage_count,
        "delegatedApprovers": [
            str(delegation.to_user_id)
            for delegation in active_delegations(session, approval.tenant_id)
        ],
    }
    targets: list[uuid.UUID | None] = list(recipients) if recipients else [None]
    for user_id in targets:
        add_notification(
            session,
            tenant_id=project.tenant_id,
            project_id=project.id,
            user_id=user_id,
            kind=KIND_APPROVAL_PENDING,
            title=title,
            body=body,
            resource_type="action_execution",
            resource_id=str(execution.id),
            link_path=link,
            metadata=metadata,
        )


def notify_approval_reminder(
    session: Session,
    project: Project,
    execution: ActionExecution,
    approval: ActionApproval,
    *,
    remaining_seconds: float,
) -> None:
    """Nudge the current stage's approvers before the SLA window closes."""

    recipients = approval_recipient_user_ids(session, approval)
    _write_sla_notice(
        session,
        project,
        execution,
        approval,
        kind=KIND_APPROVAL_REMINDER,
        title=f"审批即将超时：{execution.action_type}",
        body=(
            f"{_approval_stage_name(approval, approval.current_stage)}阶段的审批"
            f"将在 {_human_duration(remaining_seconds)} 后超时，请及时处理。"
        ),
        recipients=recipients,
        remaining_seconds=remaining_seconds,
    )


def notify_approval_escalated(
    session: Session,
    project: Project,
    execution: ActionExecution,
    approval: ActionApproval,
    *,
    remaining_seconds: float,
) -> None:
    """Escalate a stale approval to tenant owners/admins before auto-cancel."""

    recipients = approval_escalation_recipient_user_ids(session, approval)
    _write_sla_notice(
        session,
        project,
        execution,
        approval,
        kind=KIND_APPROVAL_ESCALATED,
        title=f"审批已升级：{execution.action_type}",
        body=(
            f"{_approval_stage_name(approval, approval.current_stage)}阶段的审批"
            f"将在 {_human_duration(remaining_seconds)} 后超时，已升级给租户管理员。"
        ),
        recipients=recipients,
        remaining_seconds=remaining_seconds,
    )


def _write_sla_notice(
    session: Session,
    project: Project,
    execution: ActionExecution,
    approval: ActionApproval,
    *,
    kind: str,
    title: str,
    body: str,
    recipients: list[uuid.UUID],
    remaining_seconds: float,
) -> None:
    link = _project_link(session, project, "ontology/actions/approvals")
    stages = approval.stages or []
    metadata = {
        "actionType": execution.action_type,
        "executionId": str(execution.id),
        "stageIndex": approval.current_stage,
        "stageName": _approval_stage_name(approval, approval.current_stage),
        "stageCount": len(stages) or 1,
        "remainingSeconds": int(max(0, remaining_seconds)),
        "riskTier": approval.risk_tier,
    }
    targets: list[uuid.UUID | None] = list(recipients) if recipients else [None]
    for user_id in targets:
        add_notification(
            session,
            tenant_id=project.tenant_id,
            project_id=project.id,
            user_id=user_id,
            kind=kind,
            title=title,
            body=body,
            resource_type="action_execution",
            resource_id=str(execution.id),
            link_path=link,
            metadata=metadata,
        )


def _human_duration(seconds: float) -> str:
    minutes = max(1, int(seconds // 60))
    if minutes < 60:
        return f"{minutes} 分钟"
    hours, rest = divmod(minutes, 60)
    if rest == 0:
        return f"{hours} 小时"
    return f"{hours} 小时 {rest} 分钟"


def notify_approval_result(
    session: Session,
    project: Project,
    execution: ActionExecution,
    *,
    kind: str,
    title: str,
    body: str,
    comment: str | None = None,
) -> None:
    link = _project_link(session, project, "ontology/actions/executions")
    metadata = {
        "actionType": execution.action_type,
        "executionId": str(execution.id),
        "decision": kind.rsplit(".", 1)[-1],
    }
    if comment:
        metadata["comment"] = comment
    for user_id in _requester_recipients(execution):
        add_notification(
            session,
            tenant_id=project.tenant_id,
            project_id=project.id,
            user_id=user_id,
            kind=kind,
            title=title,
            body=body,
            resource_type="action_execution",
            resource_id=str(execution.id),
            link_path=link,
            metadata=metadata,
        )


def notify_approval_cancelled(
    session: Session,
    project: Project,
    execution: ActionExecution,
    approval: ActionApproval,
    *,
    auto: bool = False,
) -> None:
    recipients: set[uuid.UUID | None] = set(approval_recipient_user_ids(session, approval))
    if auto:
        recipients.update(_requester_recipients(execution))
    if not recipients:
        recipients = {None}
    link = _project_link(session, project, "ontology/actions/approvals")
    title = "审批超时取消" if auto else "审批已取消"
    body = (
        f"{execution.action_type} 的审批"
        + ("因超时已自动取消。" if auto else "已被发起人取消。")
    )
    metadata = {
        "actionType": execution.action_type,
        "executionId": str(execution.id),
        "auto": auto,
    }
    for user_id in recipients:
        add_notification(
            session,
            tenant_id=project.tenant_id,
            project_id=project.id,
            user_id=user_id,
            kind=KIND_APPROVAL_CANCELLED,
            title=title,
            body=body,
            resource_type="action_execution",
            resource_id=str(execution.id),
            link_path=link,
            metadata=metadata,
        )


def notify_action_failed(
    session: Session,
    project: Project,
    execution: ActionExecution,
) -> None:
    link = _project_link(session, project, "ontology/actions/executions")
    error = execution.error or {}
    code = str(error.get("code") or "INTERNAL_ERROR")
    message = str(error.get("message") or "action execution failed")
    details = error.get("details") or []
    detail_text = " ".join(
        str(item.get("error")) for item in details if isinstance(item, dict) and item.get("error")
    )
    body = f"{message}：{detail_text}" if detail_text else message
    metadata = {
        "actionType": execution.action_type,
        "executionId": str(execution.id),
        "errorCode": code,
    }
    for user_id in _requester_recipients(execution):
        add_notification(
            session,
            tenant_id=project.tenant_id,
            project_id=project.id,
            user_id=user_id,
            kind=KIND_ACTION_FAILED,
            title=f"动作失败：{execution.action_type}",
            body=body,
            resource_type="action_execution",
            resource_id=str(execution.id),
            link_path=link,
            metadata=metadata,
        )


def notify_sync_failed(
    session: Session,
    project: Project,
    run: SyncRun,
    *,
    object_type: str | None,
    error: str,
) -> None:
    recipients = [
        row[0]
        for row in session.execute(
            select(Membership.user_id)
            .join(User, User.id == Membership.user_id)
            .where(
                Membership.tenant_id == project.tenant_id,
                Membership.status == "active",
                User.status == "active",
                Membership.role.in_(sorted(role.value for role in BUILDER_ROLES)),
            )
        ).all()
    ]
    link = _project_link(session, project, "ontology/integrations")
    label = object_type or "对象映射"
    metadata = {
        "mappingId": str(run.mapping_id),
        "runId": str(run.id),
        "objectType": object_type,
        "mode": run.mode,
        "attempt": run.attempt,
    }
    targets: list[uuid.UUID | None] = list(recipients) if recipients else [None]
    for user_id in targets:
        add_notification(
            session,
            tenant_id=project.tenant_id,
            project_id=project.id,
            user_id=user_id,
            kind=KIND_SYNC_FAILED,
            title=f"同步失败：{label}",
            body=error[:1000],
            resource_type="sync_run",
            resource_id=str(run.id),
            link_path=link,
            metadata=metadata,
        )


# ----------------------------------------------------------------------
# Read/acknowledge API
# ----------------------------------------------------------------------


class NotificationService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def list_notifications(
        self,
        tenant_id: uuid.UUID,
        principal: Principal,
        *,
        unread_only: bool = False,
        limit: int = 50,
        offset: int = 0,
    ) -> NotificationPage:
        self._authorize(tenant_id, principal)
        if limit < 1 or limit > 200:
            raise ValueError("limit must be between 1 and 200")
        if offset < 0:
            raise ValueError("offset must be non-negative")

        conditions = self._conditions(tenant_id, principal)
        filters = [*conditions]
        if unread_only:
            filters.append(Notification.read_at.is_(None))
        total = self.session.scalar(
            select(func.count()).select_from(Notification).where(*filters)
        )
        unread = self.session.scalar(
            select(func.count())
            .select_from(Notification)
            .where(*conditions, Notification.read_at.is_(None))
        )
        rows = self.session.scalars(
            select(Notification)
            .where(*filters)
            .order_by(Notification.created_at.desc(), Notification.id.desc())
            .limit(limit)
            .offset(offset)
        ).all()
        return NotificationPage(
            items=tuple(NotificationView.from_record(row) for row in rows),
            total=int(total or 0),
            unread=int(unread or 0),
            limit=limit,
            offset=offset,
        )

    def unread_count(self, tenant_id: uuid.UUID, principal: Principal) -> int:
        self._authorize(tenant_id, principal)
        value = self.session.scalar(
            select(func.count())
            .select_from(Notification)
            .where(*self._conditions(tenant_id, principal), Notification.read_at.is_(None))
        )
        return int(value or 0)

    def mark_read(
        self,
        tenant_id: uuid.UUID,
        notification_id: uuid.UUID,
        principal: Principal,
    ) -> NotificationView:
        self._authorize(tenant_id, principal)
        record = self.session.scalar(
            select(Notification).where(
                Notification.id == notification_id,
                Notification.tenant_id == tenant_id,
                *self._visibility(principal),
            )
        )
        if record is None:
            raise NotificationNotFound(
                "notification not found",
                details=[{"notificationId": str(notification_id)}],
            )
        if record.read_at is None:
            record.read_at = datetime.now(UTC)
            self.session.commit()
        return NotificationView.from_record(record)

    def mark_all_read(self, tenant_id: uuid.UUID, principal: Principal) -> int:
        self._authorize(tenant_id, principal)
        result = self.session.execute(
            update(Notification)
            .where(
                Notification.tenant_id == tenant_id,
                Notification.read_at.is_(None),
                *self._visibility(principal),
            )
            .values(read_at=datetime.now(UTC))
        )
        self.session.commit()
        return int(getattr(result, "rowcount", 0) or 0)

    # -- internals ---------------------------------------------------------

    def _authorize(self, tenant_id: uuid.UUID, principal: Principal) -> None:
        if not principal.is_development and principal.tenant_id != tenant_id:
            raise TenantNotFound("tenant not found")

    def _conditions(self, tenant_id: uuid.UUID, principal: Principal) -> list[Any]:
        return [Notification.tenant_id == tenant_id, *self._visibility(principal)]

    @staticmethod
    def _visibility(principal: Principal) -> list[Any]:
        if principal.is_development:
            return []
        if principal.actor_id is None:
            return [Notification.user_id.is_(None)]
        return [
            or_(
                Notification.user_id == principal.actor_id,
                Notification.user_id.is_(None),
            )
        ]
