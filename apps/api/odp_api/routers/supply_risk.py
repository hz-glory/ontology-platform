"""Supply-chain risk investigation endpoints."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query

from odp_api.dependencies import PrincipalDep, SupplyRiskServiceDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["supply-risk"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/supply-risk-incidents")
def list_incidents(
    project_id: UUID,
    principal: PrincipalDep,
    service: SupplyRiskServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    return {"items": service.list_incidents(project_id, principal, limit=limit)}


@router.get("/projects/{project_id}/supply-risk-incidents/investigate")
def investigate(
    project_id: UUID,
    principal: PrincipalDep,
    service: SupplyRiskServiceDep,
    purchase_order: Annotated[
        str, Query(alias="purchaseOrder", description="PurchaseOrder primary key, e.g. PO-00005")
    ],
) -> dict[str, Any]:
    return service.investigate(project_id, purchase_order, principal)
