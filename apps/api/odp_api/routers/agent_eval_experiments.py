"""Persisted agent eval experiments and comparison endpoints (N5)."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

from odp_api.dependencies import AgentEvalServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["agent-eval-experiments"],
    responses=ERROR_RESPONSES,
)


class RunEvalExperimentRequest(BaseModel):
    suite: str = Field(default="retail-supply-chain", min_length=1, max_length=120)
    name: str | None = Field(default=None, max_length=160)
    baseline_id: UUID | None = Field(default=None, alias="baselineId")


class CompareEvalRequest(BaseModel):
    baseline_id: UUID = Field(alias="baselineId")


@router.get("/projects/{project_id}/agent/eval/experiments")
def list_experiments(
    project_id: UUID,
    principal: PrincipalDep,
    service: AgentEvalServiceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> dict[str, Any]:
    return {"items": service.list_experiments(project_id, principal, limit=limit)}


@router.post("/projects/{project_id}/agent/eval/experiments", status_code=201)
def run_experiment(
    project_id: UUID,
    body: RunEvalExperimentRequest,
    principal: PrincipalDep,
    service: AgentEvalServiceDep,
) -> dict[str, Any]:
    return service.run_experiment(
        project_id,
        principal,
        suite=body.suite,
        name=body.name,
        baseline_id=body.baseline_id,
    )


@router.get("/projects/{project_id}/agent/eval/experiments/{experiment_id}")
def get_experiment(
    project_id: UUID,
    experiment_id: UUID,
    principal: PrincipalDep,
    service: AgentEvalServiceDep,
) -> dict[str, Any]:
    return service.get_experiment(project_id, experiment_id, principal)


@router.post("/projects/{project_id}/agent/eval/experiments/{experiment_id}/compare")
def compare_experiment(
    project_id: UUID,
    experiment_id: UUID,
    body: CompareEvalRequest,
    principal: PrincipalDep,
    service: AgentEvalServiceDep,
) -> dict[str, Any]:
    return service.compare(project_id, body.baseline_id, experiment_id, principal)
