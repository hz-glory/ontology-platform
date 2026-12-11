"""Ontology branch and three-way delta merge endpoints (N2)."""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Query, Response, status
from pydantic import BaseModel, Field

from odp_api.dependencies import (
    OntologyBranchServiceDep,
    OntologyServiceDep,
    PrincipalDep,
    RequiredRevision,
)
from odp_api.errors import ERROR_RESPONSES

router = APIRouter(
    prefix="/api/v1",
    tags=["ontology-branches"],
    responses=ERROR_RESPONSES,
)

MergeStrategy = Literal["safe", "branch-wins", "main-wins"]


class CreateBranchRequest(BaseModel):
    name: str = Field(min_length=1, max_length=160)
    from_version: int | None = Field(default=None, alias="fromVersion", ge=1)


class PutBranchDraftRequest(BaseModel):
    pack: dict[str, Any]


class MergeBranchRequest(BaseModel):
    strategy: MergeStrategy = "safe"


@router.get("/projects/{project_id}/ontology/branches")
def list_branches(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyBranchServiceDep,
) -> dict[str, Any]:
    return {"items": service.list_branches(project_id, principal)}


@router.post(
    "/projects/{project_id}/ontology/branches",
    status_code=status.HTTP_201_CREATED,
)
def create_branch(
    project_id: UUID,
    body: CreateBranchRequest,
    principal: PrincipalDep,
    service: OntologyBranchServiceDep,
) -> dict[str, Any]:
    return service.create_branch(
        project_id,
        body.name,
        principal,
        from_version=body.from_version,
    )


@router.get("/projects/{project_id}/ontology/branches/{branch_id}")
def get_branch(
    project_id: UUID,
    branch_id: UUID,
    principal: PrincipalDep,
    service: OntologyBranchServiceDep,
) -> dict[str, Any]:
    return service.get_branch(project_id, branch_id, principal)


@router.get("/projects/{project_id}/ontology/branches/{branch_id}/draft")
def get_branch_draft(
    project_id: UUID,
    branch_id: UUID,
    principal: PrincipalDep,
    service: OntologyBranchServiceDep,
) -> dict[str, Any]:
    return service.get_draft(project_id, branch_id, principal)


@router.put("/projects/{project_id}/ontology/branches/{branch_id}/draft")
def put_branch_draft(
    project_id: UUID,
    branch_id: UUID,
    body: PutBranchDraftRequest,
    expected_revision: RequiredRevision,
    principal: PrincipalDep,
    service: OntologyBranchServiceDep,
    response: Response,
) -> dict[str, Any]:
    result = service.put_draft(
        project_id, branch_id, body.pack, expected_revision, principal
    )
    response.headers["ETag"] = f'"{result["revision"]}"'
    return result


@router.post("/projects/{project_id}/ontology/branches/{branch_id}/validate")
def validate_branch(
    project_id: UUID,
    branch_id: UUID,
    principal: PrincipalDep,
    service: OntologyBranchServiceDep,
    ontology: OntologyServiceDep,
) -> dict[str, Any]:
    draft = service.get_draft(project_id, branch_id, principal)
    return ontology.validate_pack(draft["schema"]).to_dict()


@router.get("/projects/{project_id}/ontology/branches/{branch_id}/merge-plan")
def merge_plan(
    project_id: UUID,
    branch_id: UUID,
    principal: PrincipalDep,
    service: OntologyBranchServiceDep,
    strategy: Annotated[
        MergeStrategy,
        Query(description="Conflict handling strategy for the merged pack."),
    ] = "safe",
) -> dict[str, Any]:
    return service.plan_merge(project_id, branch_id, principal, strategy=strategy)


@router.post("/projects/{project_id}/ontology/branches/{branch_id}/merge")
def merge_branch(
    project_id: UUID,
    branch_id: UUID,
    expected_revision: RequiredRevision,
    body: MergeBranchRequest,
    principal: PrincipalDep,
    service: OntologyBranchServiceDep,
    response: Response,
) -> dict[str, Any]:
    result = service.merge(
        project_id,
        branch_id,
        expected_revision,
        principal,
        strategy=body.strategy,
    )
    response.headers["ETag"] = f'"{result["mainRevision"]}"'
    return result


@router.delete(
    "/projects/{project_id}/ontology/branches/{branch_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
def discard_branch(
    project_id: UUID,
    branch_id: UUID,
    principal: PrincipalDep,
    service: OntologyBranchServiceDep,
) -> None:
    service.discard_branch(project_id, branch_id, principal)


@router.get("/projects/{project_id}/ontology/branches/{branch_id}/global-plan")
def branch_global_plan(
    project_id: UUID,
    branch_id: UUID,
    principal: PrincipalDep,
    service: OntologyBranchServiceDep,
) -> dict[str, Any]:
    return service.global_plan(project_id, branch_id, principal)


@router.post("/projects/{project_id}/ontology/branches/{branch_id}/protected-review")
def approve_branch_protected_resources(
    project_id: UUID,
    branch_id: UUID,
    principal: PrincipalDep,
    service: OntologyBranchServiceDep,
) -> dict[str, Any]:
    return service.approve_protected_merge(project_id, branch_id, principal)
