"""Query Type contract and read-only execution endpoints."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import PrincipalDep, QueryServiceDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.query_schemas import (
    QueryContractResponse,
    QueryListResponse,
    QueryRunRequest,
    QueryRunResponse,
)
from odp_db.query_service import QueryContract

router = APIRouter(
    prefix="/api/v1",
    tags=["queries"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/queries",
    response_model=QueryListResponse,
)
def list_queries_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: QueryServiceDep,
) -> QueryListResponse:
    contracts = service.list_queries(project_id, principal)
    return QueryListResponse(
        items=[QueryContractResponse(**_contract_payload(item)) for item in contracts]
    )


@router.get(
    "/projects/{project_id}/queries/{query_type}/contract",
    response_model=QueryContractResponse,
)
def get_query_contract_endpoint(
    project_id: UUID,
    query_type: str,
    principal: PrincipalDep,
    service: QueryServiceDep,
) -> QueryContractResponse:
    contract = service.get_contract(project_id, query_type, principal)
    return QueryContractResponse(**_contract_payload(contract))


@router.post(
    "/projects/{project_id}/queries/{query_type}/run",
    response_model=QueryRunResponse,
)
def run_query_endpoint(
    project_id: UUID,
    query_type: str,
    body: QueryRunRequest,
    principal: PrincipalDep,
    service: QueryServiceDep,
    limit: Annotated[int | None, Query(ge=1, le=10_000)] = None,
) -> QueryRunResponse:
    result = service.run(
        project_id,
        query_type,
        body.parameters,
        principal,
        limit=limit,
    )
    return QueryRunResponse(**result.to_dict())


def _contract_payload(contract: QueryContract) -> dict[str, Any]:
    return contract.to_dict()
