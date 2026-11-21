"""Project list, create, detail, update, and archive endpoints (D9/E4-T7).

Same boundary as the tenant routes: reads need an active membership,
writes need builder+, archive needs owner/admin, and non-member access is
a uniform 404. ``DELETE`` archives (soft) — archived projects stay readable
and the per-service write guards enforce the read-only behaviour.
"""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Path

from odp_api.dependencies import PrincipalDep, ProjectServiceDep
from odp_api.project_schemas import (
    CreateProjectRequest,
    ProjectResponse,
    UpdateProjectRequest,
)
from odp_db.project_service import ProjectView

router = APIRouter(prefix="/api/v1/projects", tags=["projects"])

PathProjectId = Annotated[uuid.UUID, Path()]


@router.get("", response_model=list[ProjectResponse], responses=None)
def list_projects(service: ProjectServiceDep, principal: PrincipalDep) -> list[ProjectResponse]:
    return [_project_response(view) for view in service.list_projects(principal)]


@router.post("", response_model=ProjectResponse, status_code=201, responses=None)
def create_project(
    body: CreateProjectRequest,
    service: ProjectServiceDep,
    principal: PrincipalDep,
) -> ProjectResponse:
    view = service.create_project(
        principal,
        tenant_id=body.tenant_id,
        slug=body.slug,
        name=body.name,
        description=body.description,
        template=body.template,
    )
    if body.template is None:
        # The template path commits inside install_template; the plain path
        # commits here so the router stays the transaction owner.
        service.session.commit()
    return _project_response(view)


@router.get("/{project_id}", response_model=ProjectResponse, responses=None)
def get_project(
    project_id: PathProjectId,
    service: ProjectServiceDep,
    principal: PrincipalDep,
) -> ProjectResponse:
    return _project_response(service.get_project(principal, project_id))


@router.patch("/{project_id}", response_model=ProjectResponse, responses=None)
def update_project(
    project_id: PathProjectId,
    body: UpdateProjectRequest,
    service: ProjectServiceDep,
    principal: PrincipalDep,
) -> ProjectResponse:
    view = service.update_project(
        principal,
        project_id,
        name=body.name,
        description=body.description,
    )
    service.session.commit()
    return _project_response(view)


@router.delete("/{project_id}", response_model=ProjectResponse, responses=None)
def archive_project(
    project_id: PathProjectId,
    service: ProjectServiceDep,
    principal: PrincipalDep,
) -> ProjectResponse:
    view = service.archive_project(principal, project_id)
    service.session.commit()
    return _project_response(view)


def _project_response(view: ProjectView) -> ProjectResponse:
    return ProjectResponse(
        id=view.id,
        tenant_id=view.tenant_id,
        tenant_slug=view.tenant_slug,
        tenant_name=view.tenant_name,
        tenant_timezone=view.tenant_timezone,
        tenant_locale=view.tenant_locale,
        slug=view.slug,
        name=view.name,
        description=view.description,
        status=view.status,
        template_source=view.template_source,
        created_at=view.created_at,
        role=view.role,
    )
