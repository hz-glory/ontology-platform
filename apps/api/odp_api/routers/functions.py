"""Registry and sandboxed invocation endpoints for ontology functions."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import FunctionServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.function_schemas import (
    FunctionAggregateRequest,
    FunctionAggregateResponse,
    FunctionCallRequest,
    FunctionCallResponse,
    FunctionContractResponse,
    FunctionListResponse,
)
from odp_core.restricted_python import source_version

router = APIRouter(
    prefix="/api/v1",
    tags=["functions"],
    responses=ERROR_RESPONSES,
)


def _contract_response(contract) -> FunctionContractResponse:
    return FunctionContractResponse(
        api_name=contract.api_name,
        display_name=contract.display_name,
        version=contract.version,
        description=contract.description,
        parameters=list(contract.parameters),
        output=contract.output,
        language=contract.language,
        runtime_version=(
            source_version(contract.expression)
            if contract.language == "python-restricted"
            else None
        ),
    )


@router.get(
    "/projects/{project_id}/functions",
    response_model=FunctionListResponse,
)
def list_functions(
    project_id: UUID,
    principal: PrincipalDep,
    service: FunctionServiceDep,
) -> FunctionListResponse:
    return FunctionListResponse(
        items=[_contract_response(item) for item in service.list_functions(project_id, principal)]
    )


@router.post(
    "/projects/{project_id}/functions/{name}/call",
    response_model=FunctionCallResponse,
)
def call_function_endpoint(
    project_id: UUID,
    name: str,
    body: FunctionCallRequest,
    principal: PrincipalDep,
    service: FunctionServiceDep,
) -> FunctionCallResponse:
    result = service.call(project_id, name, body.inputs, principal)
    return FunctionCallResponse(
        function=str(result["function"]),
        version=int(result["version"]),
        value=result["value"],
        duration_ms=int(result["durationMs"]),
    )


@router.post(
    "/projects/{project_id}/functions/{name}/aggregate",
    response_model=FunctionAggregateResponse,
)
def aggregate_function(
    project_id: UUID,
    name: str,
    body: FunctionAggregateRequest,
    principal: PrincipalDep,
    service: FunctionServiceDep,
) -> FunctionAggregateResponse:
    result = service.aggregate(
        project_id,
        name,
        body.inputs,
        principal,
        object_type=body.object_type,
        reducer=body.reduce,
        limit=body.limit,
    )
    return FunctionAggregateResponse(
        function=str(result["function"]),
        version=int(result["version"]),
        object_type=str(result["objectType"]),
        reduce=str(result["reduce"]),
        value=result["value"],
        samples=int(result["samples"]),
    )
