from __future__ import annotations

import uuid
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_action_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.action_service import (
    ActionAlreadyCompensated,
    ActionApprovalView,
    ActionApprovalVoteView,
    ActionCancellationForbidden,
    ActionCompensationReasonRequired,
    ActionCompensationUnavailable,
    ActionCompensationWindowExpired,
    ActionContract,
    ActionCriterionFailed,
    ActionExecutionNotFound,
    ActionExecutionPage,
    ActionExecutionView,
    ActionImpact,
    ActionParameterView,
    ActionPreview,
    ActionTargetView,
    ActionValidationFailed,
    ActionValidationIssue,
    ApprovalNotPending,
    SelfApprovalForbidden,
)
from odp_db.outbox_service import OutboxEventView


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal() -> Principal:
    return Principal(
        subject="action-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )


def _contract() -> ActionContract:
    return ActionContract(
        action_type="ApproveRefund",
        display_name="Approve refund",
        description="Approve a pending refund.",
        version=3,
        target_parameter="refund",
        target_object_type="Refund",
        parameter_schema={
            "type": "object",
            "properties": {"refund": {"type": "object"}},
            "required": ["refund"],
        },
        parameters=(
            ActionParameterView(
                name="refund",
                display_name="Refund",
                description=None,
                required=True,
                multiple=False,
                data_type={"type": "objectRef", "objectType": "Refund"},
                schema={"type": "object"},
            ),
        ),
        rules=({"type": "modifyObject", "object": "$refund"},),
        submission_criteria=({"engine": "cel", "expression": "true"},),
        side_effects=({"type": "event", "topic": "refund.approved"},),
        permissions={"execute": {"roles": ["finance-approver"]}},
        requires_approval=True,
        approval={
            "requiredRoles": ["finance-approver"],
            "requiredGroups": ["finance"],
            "quorum": 1,
            "timeout": "PT24H",
        },
        risk_tier="high",
        action_config={"apiName": "ApproveRefund"},
        compensation={
            "action": "ReverseRefund",
            "window": "PT24H",
            "mode": "manual",
        },
    )


def test_contract_endpoint_returns_parameters_and_approval(client: TestClient) -> None:
    project_id = uuid.uuid4()
    calls: dict[str, Any] = {}

    class FakeService:
        def get_contract(
            self,
            requested_project_id: uuid.UUID,
            action_type: str,
            principal: Principal,
        ) -> ActionContract:
            calls.update(
                project_id=requested_project_id,
                action_type=action_type,
                principal=principal,
            )
            return _contract()

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.get(f"/api/v1/projects/{project_id}/actions/ApproveRefund/contract")

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["actionType"] == "ApproveRefund"
    assert payload["version"] == 3
    assert payload["targetParameter"] == "refund"
    assert payload["targetObjectType"] == "Refund"
    assert payload["requiresApproval"] is True
    assert payload["approval"]["quorum"] == 1
    assert payload["compensation"] == {
        "action": "ReverseRefund",
        "window": "PT24H",
        "mode": "manual",
    }
    assert payload["parameters"][0]["name"] == "refund"
    assert payload["parameters"][0]["schema"] == {"type": "object"}
    assert payload["parameterSchema"]["required"] == ["refund"]
    assert calls["action_type"] == "ApproveRefund"


def test_test_endpoint_returns_target_and_normalized_input(client: TestClient) -> None:
    project_id = uuid.uuid4()
    target = ActionTargetView(
        id=uuid.uuid4(),
        object_type="Refund",
        primary_key="RF-1",
        title="REF-1001",
        revision=2,
    )
    preview = ActionPreview(
        contract=_contract(),
        target=target,
        parameters={
            "refund": {"objectType": "Refund", "primaryKey": "RF-1"},
            "reason": "approved",
        },
    )

    class FakeService:
        def test_action(
            self,
            requested_project_id: uuid.UUID,
            action_type: str,
            parameters: dict[str, Any],
            principal: Principal,
        ) -> ActionPreview:
            assert parameters == {
                "refund": {"objectType": "Refund", "primaryKey": "RF-1"},
                "reason": "approved",
            }
            return preview

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{project_id}/actions/ApproveRefund/test",
        json={
            "parameters": {
                "refund": {"objectType": "Refund", "primaryKey": "RF-1"},
                "reason": "approved",
            }
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["valid"] is True
    assert payload["target"] == {
        "id": str(target.id),
        "objectType": "Refund",
        "primaryKey": "RF-1",
        "title": "REF-1001",
        "revision": 2,
    }
    assert payload["input"]["reason"] == "approved"
    assert payload["requiresApproval"] is True
    assert payload["impact"] is None


def test_test_endpoint_returns_impact_preview(client: TestClient) -> None:
    project_id = uuid.uuid4()
    preview = ActionPreview(
        contract=_contract(),
        target=None,
        parameters={"reason": "approved"},
        impact=ActionImpact(
            objects=(
                {
                    "ruleIndex": 0,
                    "operation": "update",
                    "objectType": "Refund",
                    "primaryKey": "RF-1",
                    "revisionBefore": 1,
                    "revisionAfter": 2,
                    "changes": {"status": {"before": "pending", "after": "approved"}},
                },
            ),
            side_effects=(
                {
                    "index": 0,
                    "type": "event",
                    "delivery": "outbox",
                    "topic": "refund.approved",
                    "idempotencyKey": "RF-1:1",
                    "payload": {"refundId": "RF-1"},
                },
            ),
            warnings=("该动作需要人工审批；预览展示的是批准后的写入。",),
        ),
    )

    class FakeService:
        def test_action(self, *args: Any, **kwargs: Any) -> ActionPreview:
            return preview

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()
    response = client.post(
        f"/api/v1/projects/{project_id}/actions/ApproveRefund/test",
        json={"parameters": {"reason": "approved"}},
    )
    assert response.status_code == 200, response.text
    impact = response.json()["impact"]
    assert impact["objects"][0]["changes"]["status"]["after"] == "approved"
    assert impact["sideEffects"][0]["topic"] == "refund.approved"
    assert len(impact["warnings"]) == 1


def test_test_endpoint_maps_validation_issues(client: TestClient) -> None:
    class FakeService:
        def test_action(self, *args: Any, **kwargs: Any) -> ActionPreview:
            raise ActionValidationFailed(
                [
                    ActionValidationIssue(
                        path="parameters.refund",
                        code="MISSING_REQUIRED",
                        message="'refund' is a required property",
                    )
                ]
            )

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/actions/ApproveRefund/test",
        json={"parameters": {}},
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "ACTION_VALIDATION_FAILED"
    assert error["details"] == [
        {
            "path": "parameters.refund",
            "code": "MISSING_REQUIRED",
            "message": "'refund' is a required property",
        }
    ]


def _execution() -> ActionExecutionView:
    target = ActionTargetView(
        id=uuid.uuid4(),
        object_type="Refund",
        primary_key="RF-1",
        title="REF-1001",
        revision=2,
    )
    now = datetime(2026, 10, 29, 12, 0, tzinfo=UTC)
    return ActionExecutionView(
        id=uuid.uuid4(),
        action_type="ApproveRefund",
        action_version=3,
        status="succeeded",
        target=target,
        parameters={
            "refund": {"objectType": "Refund", "primaryKey": "RF-1"},
            "reason": "approved",
        },
        result={"rules": [{"index": 0, "type": "modifyObject"}]},
        error=None,
        audit_event_ids=(str(uuid.uuid4()), str(uuid.uuid4())),
        approval=None,
        requested_by="action-api-test",
        created_at=now,
        updated_at=now,
        compensation={
            "action": "ReverseRefund",
            "window": "PT24H",
            "mode": "manual",
            "expiredAt": "2026-10-30T12:00:00+00:00",
            "available": True,
            "reason": None,
            "reasonRequired": True,
        },
    )


def _outbox_event_view() -> OutboxEventView:
    now = datetime(2026, 10, 29, 12, 0, tzinfo=UTC)
    return OutboxEventView(
        id=uuid.uuid4(),
        project_id=uuid.uuid4(),
        topic="retail.shipment.status_changed",
        payload={"type": "webhook", "url": "mock://ok"},
        status="dead",
        attempts=3,
        available_at=now,
        idempotency_key="SH-1:execution",
        last_error="webhook returned HTTP 500",
        processed_at=now,
        created_at=now,
        updated_at=now,
    )


def test_execution_outbox_events_endpoint_returns_events(client: TestClient) -> None:
    project_id = uuid.uuid4()
    execution_id = uuid.uuid4()
    event = _outbox_event_view()
    calls: dict[str, Any] = {}

    class FakeService:
        def list_execution_outbox_events(
            self,
            requested_project_id: uuid.UUID,
            requested_execution_id: uuid.UUID,
            principal: Principal,
        ) -> tuple[OutboxEventView, ...]:
            calls.update(
                project_id=requested_project_id,
                execution_id=requested_execution_id,
                principal=principal,
            )
            return (event,)

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{project_id}/action-executions/{execution_id}/outbox-events"
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 1
    assert payload["items"][0]["id"] == str(event.id)
    assert payload["items"][0]["status"] == "dead"
    assert payload["items"][0]["attempts"] == 3
    assert payload["items"][0]["lastError"] == "webhook returned HTTP 500"
    assert calls["project_id"] == project_id
    assert calls["execution_id"] == execution_id


def test_execute_endpoint_returns_execution_and_forwards_idempotency_key(
    client: TestClient,
) -> None:
    project_id = uuid.uuid4()
    execution = _execution()
    calls: dict[str, Any] = {}

    class FakeService:
        def execute(
            self,
            requested_project_id: uuid.UUID,
            action_type: str,
            parameters: dict[str, Any],
            principal: Principal,
            *,
            idempotency_key: str,
        ) -> ActionExecutionView:
            calls.update(
                project_id=requested_project_id,
                action_type=action_type,
                parameters=parameters,
                principal=principal,
                idempotency_key=idempotency_key,
            )
            return execution

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{project_id}/actions/ApproveRefund/execute",
        headers={"Idempotency-Key": "refund-exec-1"},
        json={
            "parameters": {
                "refund": {"objectType": "Refund", "primaryKey": "RF-1"},
                "reason": "approved",
            }
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["id"] == str(execution.id)
    assert payload["actionType"] == "ApproveRefund"
    assert payload["actionVersion"] == 3
    assert payload["status"] == "succeeded"
    assert payload["target"]["primaryKey"] == "RF-1"
    assert payload["result"]["rules"][0]["type"] == "modifyObject"
    assert payload["auditEventIds"] == list(execution.audit_event_ids)
    assert calls["project_id"] == project_id
    assert calls["action_type"] == "ApproveRefund"
    assert calls["parameters"]["reason"] == "approved"
    assert calls["idempotency_key"] == "refund-exec-1"


def test_execute_endpoint_requires_idempotency_key(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: pytest.fail(
        "service must not be called without an Idempotency-Key"
    )

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/actions/ApproveRefund/execute",
        json={"parameters": {}},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


def test_execute_endpoint_maps_domain_failure(client: TestClient) -> None:
    class FakeService:
        def execute(self, *args: Any, **kwargs: Any) -> ActionExecutionView:
            raise ActionCriterionFailed(
                [
                    {
                        "path": "submissionCriteria[0]",
                        "expression": "refund.status == 'pending'",
                        "message": "只有待审批退款可以审批",
                        "severity": "error",
                    }
                ]
            )

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/actions/ApproveRefund/execute",
        headers={"Idempotency-Key": "refund-exec-2"},
        json={"parameters": {}},
    )

    assert response.status_code == 422
    error = response.json()["error"]
    assert error["code"] == "ACTION_CRITERION_FAILED"
    assert error["details"][0]["path"] == "submissionCriteria[0]"


def _compensation_execution(original_id: uuid.UUID) -> ActionExecutionView:
    execution = _execution()
    return ActionExecutionView(
        id=uuid.uuid4(),
        action_type="ReverseRefund",
        action_version=execution.action_version,
        status="succeeded",
        target=execution.target,
        parameters={
            "refund": {"objectType": "Refund", "primaryKey": "RF-1"},
            "reason": "customer returned the item",
        },
        result={"rules": [{"index": 0, "type": "modifyObject"}]},
        error=None,
        audit_event_ids=execution.audit_event_ids,
        approval=None,
        requested_by=execution.requested_by,
        created_at=execution.created_at,
        updated_at=execution.updated_at,
        compensates_execution_id=original_id,
        compensation_reason="customer returned the item",
    )


def test_compensate_endpoint_forwards_reason_and_idempotency_key(
    client: TestClient,
) -> None:
    project_id = uuid.uuid4()
    original_id = uuid.uuid4()
    execution = _compensation_execution(original_id)
    calls: dict[str, Any] = {}

    class FakeService:
        def compensate_execution(
            self,
            requested_project_id: uuid.UUID,
            requested_execution_id: uuid.UUID,
            parameters: dict[str, Any],
            principal: Principal,
            *,
            idempotency_key: str,
            reason: str | None,
        ) -> ActionExecutionView:
            calls.update(
                project_id=requested_project_id,
                execution_id=requested_execution_id,
                parameters=parameters,
                principal=principal,
                idempotency_key=idempotency_key,
                reason=reason,
            )
            return execution

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{project_id}/action-executions/{original_id}/compensate",
        headers={"Idempotency-Key": "comp-reverse-1"},
        json={
            "parameters": {
                "refund": {"objectType": "Refund", "primaryKey": "RF-1"},
            },
            "reason": "customer returned the item",
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["id"] == str(execution.id)
    assert payload["actionType"] == "ReverseRefund"
    assert payload["status"] == "succeeded"
    assert payload["compensatesExecutionId"] == str(original_id)
    assert payload["compensatedByExecutionId"] is None
    assert payload["compensationReason"] == "customer returned the item"
    assert calls["project_id"] == project_id
    assert calls["execution_id"] == original_id
    assert calls["parameters"]["refund"]["primaryKey"] == "RF-1"
    assert calls["idempotency_key"] == "comp-reverse-1"
    assert calls["reason"] == "customer returned the item"


def test_compensate_endpoint_requires_idempotency_key(client: TestClient) -> None:
    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: pytest.fail(
        "service must not be called without an Idempotency-Key"
    )

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/action-executions/{uuid.uuid4()}/compensate",
        json={"parameters": {}},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "IDEMPOTENCY_KEY_REQUIRED"


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (
            ActionCompensationUnavailable(uuid.uuid4(), "no compensation action"),
            409,
            "COMPENSATION_NOT_AVAILABLE",
        ),
        (
            ActionCompensationWindowExpired(
                uuid.uuid4(),
                "PT24H",
                datetime(2026, 10, 30, 12, 0, tzinfo=UTC),
            ),
            409,
            "COMPENSATION_WINDOW_EXPIRED",
        ),
        (
            ActionAlreadyCompensated(uuid.uuid4(), uuid.uuid4(), "succeeded"),
            409,
            "ACTION_ALREADY_COMPENSATED",
        ),
        (
            ActionCompensationReasonRequired(uuid.uuid4()),
            422,
            "COMPENSATION_REASON_REQUIRED",
        ),
    ],
)
def test_compensate_endpoint_maps_domain_errors(
    client: TestClient,
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    class FakeService:
        def compensate_execution(self, *args: Any, **kwargs: Any) -> ActionExecutionView:
            raise error

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/action-executions/{uuid.uuid4()}/compensate",
        headers={"Idempotency-Key": "comp-reverse-error"},
        json={"parameters": {}},
    )

    assert response.status_code == status_code, response.text
    assert response.json()["error"]["code"] == code


def test_action_routes_are_in_openapi(client: TestClient) -> None:
    openapi = client.get("/openapi.json").json()
    paths = openapi["paths"]
    assert "/api/v1/projects/{project_id}/actions/{action_type}/contract" in paths
    assert "/api/v1/projects/{project_id}/actions/{action_type}/test" in paths
    assert "/api/v1/projects/{project_id}/actions/{action_type}/execute" in paths
    assert "/api/v1/projects/{project_id}/action-executions" in paths
    assert "/api/v1/projects/{project_id}/action-executions/{execution_id}" in paths
    assert "/api/v1/projects/{project_id}/action-executions/inbox" in paths
    assert (
        "/api/v1/projects/{project_id}/action-executions/{execution_id}/approve"
        in paths
    )
    assert (
        "/api/v1/projects/{project_id}/action-executions/{execution_id}/reject"
        in paths
    )
    assert (
        "/api/v1/projects/{project_id}/action-executions/{execution_id}/cancel"
        in paths
    )
    assert (
        "/api/v1/projects/{project_id}/action-executions/{execution_id}/compensate"
        in paths
    )
    assert (
        "/api/v1/projects/{project_id}/action-executions/{execution_id}/outbox-events"
        in paths
    )


def _approval(status: str = "pending") -> ActionApprovalView:
    return ActionApprovalView(
        id=uuid.uuid4(),
        status=status,
        required_roles=("finance-approver",),
        required_groups=("finance",),
        quorum=2,
        approval_count=1,
        timeout="PT24H",
        requested_by="action-api-test",
        decided_at=None,
        votes=(
            ActionApprovalVoteView(
                voter_subject="finance-lead",
                decision="approve",
                comment="looks good",
                created_at=datetime.now(UTC),
            ),
        ),
    )


def _pending_execution() -> ActionExecutionView:
    execution = _execution()
    return ActionExecutionView(
        id=execution.id,
        action_type=execution.action_type,
        action_version=execution.action_version,
        status="pending_approval",
        target=execution.target,
        parameters=execution.parameters,
        result=None,
        error=None,
        audit_event_ids=execution.audit_event_ids,
        approval=_approval(),
        requested_by=execution.requested_by,
        created_at=execution.created_at,
        updated_at=execution.updated_at,
        compensation=execution.compensation,
    )


def test_inbox_endpoint_returns_pending_approvals(client: TestClient) -> None:
    project_id = uuid.uuid4()
    execution = _pending_execution()
    calls: dict[str, Any] = {}

    class FakeService:
        def list_approval_inbox(
            self,
            requested_project_id: uuid.UUID,
            principal: Principal,
            *,
            limit: int,
            offset: int,
        ) -> ActionExecutionPage:
            calls.update(
                project_id=requested_project_id,
                principal=principal,
                limit=limit,
                offset=offset,
            )
            return ActionExecutionPage(
                items=(execution,), total=1, limit=limit, offset=offset
            )

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{project_id}/action-executions/inbox",
        params={"limit": 20, "offset": 5},
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 1
    assert payload["limit"] == 20
    assert payload["offset"] == 5
    assert payload["items"][0]["id"] == str(execution.id)
    assert payload["items"][0]["status"] == "pending_approval"
    assert payload["items"][0]["requestedBy"] == "action-api-test"
    assert payload["items"][0]["approval"]["status"] == "pending"
    assert payload["items"][0]["approval"]["requestedBy"] == "action-api-test"
    assert payload["items"][0]["approval"]["quorum"] == 2
    assert payload["items"][0]["approval"]["currentStage"] == 0
    assert payload["items"][0]["approval"]["stageCount"] == 1
    assert payload["items"][0]["compensation"]["action"] == "ReverseRefund"
    assert payload["items"][0]["compensation"]["available"] is True
    assert payload["items"][0]["compensation"]["reasonRequired"] is True
    assert payload["items"][0]["approval"]["stageRemindedAt"] is None
    assert payload["items"][0]["approval"]["stageEscalatedAt"] is None
    # §9.54：投票明细随审批快照透出（camelCase 别名）。
    votes = payload["items"][0]["approval"]["votes"]
    assert votes[0]["voterSubject"] == "finance-lead"
    assert votes[0]["decision"] == "approve"
    assert votes[0]["comment"] == "looks good"
    assert calls["project_id"] == project_id
    assert calls["limit"] == 20
    assert calls["offset"] == 5


@pytest.mark.parametrize(
    ("action", "method_name", "result_status"),
    [
        ("approve", "approve_execution", "succeeded"),
        ("reject", "reject_execution", "rejected"),
        ("cancel", "cancel_execution", "cancelled"),
    ],
)
def test_decision_endpoints_forward_comment(
    client: TestClient,
    action: str,
    method_name: str,
    result_status: str,
) -> None:
    project_id = uuid.uuid4()
    execution = _pending_execution()
    calls: dict[str, Any] = {}

    class FakeService:
        def __getattr__(self, name: str) -> Any:
            def handler(*args: Any, **kwargs: Any) -> ActionExecutionView:
                calls["method"] = name
                calls["args"] = args
                calls["comment"] = kwargs.get("comment")
                return ActionExecutionView(
                    id=execution.id,
                    action_type=execution.action_type,
                    action_version=execution.action_version,
                    status=result_status,
                    target=execution.target,
                    parameters=execution.parameters,
                    result=None,
                    error=None,
                    audit_event_ids=execution.audit_event_ids,
                    approval=_approval("approved"),
                    requested_by=execution.requested_by,
                    created_at=execution.created_at,
                    updated_at=execution.updated_at,
                )

            return handler

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{project_id}/action-executions/{execution.id}/{action}",
        json={"comment": f"{action} comment"},
    )

    assert response.status_code == 200, response.text
    assert response.json()["status"] == result_status
    assert calls["method"] == method_name
    assert calls["args"][0] == project_id
    assert calls["args"][1] == execution.id
    assert calls["comment"] == f"{action} comment"


def test_decision_endpoint_allows_missing_body(client: TestClient) -> None:
    execution = _pending_execution()
    calls: dict[str, Any] = {}

    class FakeService:
        def approve_execution(
            self,
            project_id: uuid.UUID,
            execution_id: uuid.UUID,
            principal: Principal,
            *,
            comment: str | None,
        ) -> ActionExecutionView:
            calls["comment"] = comment
            return execution

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/action-executions/{execution.id}/approve"
    )

    assert response.status_code == 200, response.text
    assert calls["comment"] is None


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (
            ActionExecutionNotFound(uuid.uuid4()),
            404,
            "ACTION_NOT_FOUND",
        ),
        (
            ApprovalNotPending(uuid.uuid4(), "succeeded"),
            409,
            "APPROVAL_NOT_PENDING",
        ),
        (
            SelfApprovalForbidden(uuid.uuid4()),
            403,
            "SELF_APPROVAL_FORBIDDEN",
        ),
        (
            ActionCancellationForbidden(uuid.uuid4()),
            403,
            "FORBIDDEN",
        ),
    ],
)
def test_decision_endpoint_maps_domain_errors(
    client: TestClient,
    error: Exception,
    status_code: int,
    code: str,
) -> None:
    class FakeService:
        def approve_execution(self, *args: Any, **kwargs: Any) -> ActionExecutionView:
            raise error

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.post(
        f"/api/v1/projects/{uuid.uuid4()}/action-executions/{uuid.uuid4()}/approve"
    )

    assert response.status_code == status_code, response.text
    assert response.json()["error"]["code"] == code


def test_execution_log_endpoint_returns_page_and_forwards_filters(
    client: TestClient,
) -> None:
    project_id = uuid.uuid4()
    execution = _execution()
    calls: dict[str, Any] = {}

    class FakeService:
        def list_executions(
            self,
            requested_project_id: uuid.UUID,
            principal: Principal,
            *,
            status: str | None,
            action_type: str | None,
            actor: str | None,
            target_object_type: str | None,
            target_primary_key: str | None,
            created_from: datetime | None,
            created_to: datetime | None,
            limit: int,
            offset: int,
        ) -> ActionExecutionPage:
            calls.update(
                project_id=requested_project_id,
                principal=principal,
                status=status,
                action_type=action_type,
                actor=actor,
                target_object_type=target_object_type,
                target_primary_key=target_primary_key,
                created_from=created_from,
                created_to=created_to,
                limit=limit,
                offset=offset,
            )
            return ActionExecutionPage(
                items=(execution,), total=7, limit=limit, offset=offset
            )

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{project_id}/action-executions",
        params={
            "status": "succeeded",
            "action_type": "ApproveRefund",
            "actor": "action-api-test",
            "target_object_type": "Refund",
            "target_primary_key": "RF-1",
            "created_from": "2026-10-01T00:00:00Z",
            "created_to": "2026-10-31T00:00:00Z",
            "limit": 20,
            "offset": 3,
        },
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 7
    assert payload["limit"] == 20
    assert payload["offset"] == 3
    assert payload["items"][0]["id"] == str(execution.id)
    assert payload["items"][0]["requestedBy"] == "action-api-test"
    assert calls["project_id"] == project_id
    assert calls["status"] == "succeeded"
    assert calls["action_type"] == "ApproveRefund"
    assert calls["actor"] == "action-api-test"
    assert calls["target_object_type"] == "Refund"
    assert calls["target_primary_key"] == "RF-1"
    assert calls["created_from"] == datetime(2026, 10, 1, tzinfo=UTC)
    assert calls["created_to"] == datetime(2026, 10, 31, tzinfo=UTC)
    assert calls["limit"] == 20
    assert calls["offset"] == 3


def test_execution_detail_endpoint_returns_execution(client: TestClient) -> None:
    project_id = uuid.uuid4()
    execution = _execution()
    calls: dict[str, Any] = {}

    class FakeService:
        def get_execution(
            self,
            requested_project_id: uuid.UUID,
            execution_id: uuid.UUID,
            principal: Principal,
        ) -> ActionExecutionView:
            calls.update(
                project_id=requested_project_id,
                execution_id=execution_id,
                principal=principal,
            )
            return execution

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{project_id}/action-executions/{execution.id}"
    )

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["id"] == str(execution.id)
    assert payload["status"] == "succeeded"
    assert payload["target"]["primaryKey"] == "RF-1"
    assert calls["project_id"] == project_id
    assert calls["execution_id"] == execution.id


def test_execution_detail_endpoint_maps_missing_execution(client: TestClient) -> None:
    execution_id = uuid.uuid4()

    class FakeService:
        def get_execution(self, *args: Any, **kwargs: Any) -> ActionExecutionView:
            raise ActionExecutionNotFound(execution_id)

    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_action_service] = lambda: FakeService()

    response = client.get(
        f"/api/v1/projects/{uuid.uuid4()}/action-executions/{execution_id}"
    )

    assert response.status_code == 404, response.text
    error = response.json()["error"]
    assert error["code"] == "ACTION_NOT_FOUND"
    assert error["details"] == [{"executionId": str(execution_id)}]
