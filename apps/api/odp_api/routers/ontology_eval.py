"""Schema-only vs ontology-grounded A/B evaluation endpoint (E4)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import OntologyEvalServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES
from odp_api.ontology_eval_schemas import (
    OntologyEvalCaseResponse,
    OntologyEvalRequest,
    OntologyEvalResponse,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["ontology-eval"],
    responses=ERROR_RESPONSES,
)


@router.post("/projects/{project_id}/ontology-eval", response_model=OntologyEvalResponse)
def run_ontology_eval(
    project_id: UUID,
    payload: OntologyEvalRequest,
    principal: PrincipalDep,
    service: OntologyEvalServiceDep,
) -> OntologyEvalResponse:
    result = service.run(project_id, principal)
    return OntologyEvalResponse(
        project_id=result["projectId"],
        cases=[OntologyEvalCaseResponse(**item) for item in result["cases"]],
        baseline_score=result["baselineScore"],
        grounded_score=result["groundedScore"],
        delta=result["delta"],
        improved=result["improved"],
        regressed=result["regressed"],
        passed=result["passed"],
        note=result["note"],
    )
