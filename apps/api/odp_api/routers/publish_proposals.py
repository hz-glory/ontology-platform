"""FDE publish proposal endpoints (P1-5)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter

from odp_api.dependencies import (
    OntologyServiceDep,
    PrincipalDep,
    RequiredRevision,
)
from odp_api.errors import ERROR_RESPONSES
from odp_api.schemas import (
    DecidePublishProposalRequest,
    PublishProposalListResponse,
    PublishProposalResponse,
    SubmitPublishProposalRequest,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["ontology"],
    responses=ERROR_RESPONSES,
)


def _response(view) -> PublishProposalResponse:
    return PublishProposalResponse(**view.to_dict())


@router.get(
    "/projects/{project_id}/ontology/publish-proposals",
    response_model=PublishProposalListResponse,
)
def list_publish_proposals_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> PublishProposalListResponse:
    return PublishProposalListResponse(
        items=[_response(view) for view in service.list_publish_proposals(project_id, principal)]
    )


@router.post(
    "/projects/{project_id}/ontology/publish-proposals",
    response_model=PublishProposalResponse,
    status_code=201,
)
def submit_publish_proposal_endpoint(
    project_id: UUID,
    body: SubmitPublishProposalRequest | None,
    revision: RequiredRevision,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> PublishProposalResponse:
    return _response(
        service.submit_publish_proposal(
            project_id,
            revision,
            principal,
            note=body.note if body is not None else None,
        )
    )


@router.get(
    "/projects/{project_id}/ontology/publish-proposals/{proposal_id}",
    response_model=PublishProposalResponse,
)
def get_publish_proposal_endpoint(
    project_id: UUID,
    proposal_id: UUID,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> PublishProposalResponse:
    del project_id  # proposal ids are globally unique; service scopes via its project
    return _response(service.get_publish_proposal(proposal_id, principal))


@router.post(
    "/projects/{project_id}/ontology/publish-proposals/{proposal_id}/approve",
    response_model=PublishProposalResponse,
)
def approve_publish_proposal_endpoint(
    project_id: UUID,
    proposal_id: UUID,
    body: DecidePublishProposalRequest | None,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> PublishProposalResponse:
    del project_id
    return _response(
        service.decide_publish_proposal(
            proposal_id,
            principal,
            approve=True,
            note=body.note if body is not None else None,
        )
    )


@router.post(
    "/projects/{project_id}/ontology/publish-proposals/{proposal_id}/reject",
    response_model=PublishProposalResponse,
)
def reject_publish_proposal_endpoint(
    project_id: UUID,
    proposal_id: UUID,
    body: DecidePublishProposalRequest | None,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> PublishProposalResponse:
    del project_id
    return _response(
        service.decide_publish_proposal(
            proposal_id,
            principal,
            approve=False,
            note=body.note if body is not None else None,
        )
    )


@router.post(
    "/projects/{project_id}/ontology/publish-proposals/{proposal_id}/protected-review"
)
def approve_proposal_protected_resources(
    proposal_id: UUID,
    principal: PrincipalDep,
    service: OntologyServiceDep,
    project_id: UUID,
) -> dict[str, Any]:
    del project_id
    return service.approve_protected_proposal(proposal_id, principal)
