"""Order fulfillment risk investigation endpoints."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import FulfillmentRiskServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["fulfillment-risk"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/fulfillment-risks")
def list_risks(
    project_id: UUID,
    principal: PrincipalDep,
    service: FulfillmentRiskServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    return {"items": service.list_risks(project_id, principal, limit=limit)}


@router.get("/projects/{project_id}/fulfillment-risks/investigate")
def investigate(
    project_id: UUID,
    principal: PrincipalDep,
    service: FulfillmentRiskServiceDep,
    sales_order: Annotated[
        str, Query(alias="salesOrder", description="SalesOrder primary key, e.g. SO-00001")
    ],
) -> dict[str, Any]:
    return service.investigate(project_id, sales_order, principal)
