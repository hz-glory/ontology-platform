"""Action contract and validation-preview endpoints."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import (
    ActionServiceDep,
    IdempotencyKeyDep,
    PrincipalDep,
)
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import (
    ActionBatchRequest,
    ActionBatchResponse,
    ActionContractResponse,
    ActionExecuteRequest,
    ActionExecutionResponse,
    ActionImpactResponse,
    ActionPreviewResponse,
    ActionTargetResponse,
    ActionTestRequest,
)
from odp_db.action_service import ActionContract, ActionTargetView

router = APIRouter(
    prefix="/api/v1",
    tags=["actions"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/actions/{action_type}/contract",
    response_model=ActionContractResponse,
)
def get_action_contract_endpoint(
    project_id: UUID,
    action_type: str,
    principal: PrincipalDep,
    service: ActionServiceDep,
) -> ActionContractResponse:
    contract = service.get_contract(project_id, action_type, principal)
    return ActionContractResponse(**_contract_payload(contract))


@router.post(
    "/projects/{project_id}/actions/{action_type}/test",
    response_model=ActionPreviewResponse,
)
def test_action_endpoint(
    project_id: UUID,
    action_type: str,
    body: ActionTestRequest,
    principal: PrincipalDep,
    service: ActionServiceDep,
) -> ActionPreviewResponse:
    preview = service.test_action(project_id, action_type, body.parameters, principal)
    return ActionPreviewResponse(
        **_contract_payload(preview.contract),
        valid=True,
        target=_target_response(preview.target),
        input=preview.parameters,
        impact=(
            ActionImpactResponse(**preview.impact.to_dict())
            if preview.impact is not None
            else None
        ),
    )


@router.post(
    "/projects/{project_id}/actions/{action_type}/execute",
    response_model=ActionExecutionResponse,
)
def execute_action_endpoint(
    project_id: UUID,
    action_type: str,
    body: ActionExecuteRequest,
    idempotency_key: IdempotencyKeyDep,
    principal: PrincipalDep,
    service: ActionServiceDep,
) -> ActionExecutionResponse:
    execution = service.execute(
        project_id,
        action_type,
        body.parameters,
        principal,
        idempotency_key=idempotency_key,
    )
    return ActionExecutionResponse(**execution.to_dict())


@router.post(
    "/projects/{project_id}/actions/{action_type}/batch",
    response_model=ActionBatchResponse,
)
def execute_action_batch_endpoint(
    project_id: UUID,
    action_type: str,
    body: ActionBatchRequest,
    idempotency_key: IdempotencyKeyDep,
    principal: PrincipalDep,
    service: ActionServiceDep,
) -> ActionBatchResponse:
    """Execute one targeted action over multiple objects (PRD §2.2 P1)."""

    result = service.execute_batch(
        project_id,
        action_type,
        body.primary_keys,
        body.parameters,
        principal,
        idempotency_key=idempotency_key,
    )
    service.session.commit()
    return ActionBatchResponse.model_validate(result.to_dict())


def _contract_payload(contract: ActionContract) -> dict[str, Any]:
    return {
        "action_type": contract.action_type,
        "display_name": contract.display_name,
        "description": contract.description,
        "version": contract.version,
        "target_parameter": contract.target_parameter,
        "target_object_type": contract.target_object_type,
        "parameter_schema": contract.parameter_schema,
        "parameters": [
            {
                "name": parameter.name,
                "display_name": parameter.display_name,
                "description": parameter.description,
                "required": parameter.required,
                "multiple": parameter.multiple,
                "data_type": parameter.data_type,
                "schema": parameter.schema,
                "validation": parameter.validation,
            }
            for parameter in contract.parameters
        ],
        "rules": list(contract.rules),
        "submission_criteria": list(contract.submission_criteria),
        "side_effects": list(contract.side_effects),
        "permissions": contract.permissions,
        "requires_approval": contract.requires_approval,
        "approval": contract.approval,
        "risk_tier": contract.risk_tier,
        "compensation": contract.compensation,
    }


def _target_response(target: ActionTargetView | None) -> ActionTargetResponse | None:
    if target is None:
        return None
    return ActionTargetResponse(
        id=target.id,
        object_type=target.object_type,
        primary_key=target.primary_key,
        title=target.title,
        revision=target.revision,
    )
