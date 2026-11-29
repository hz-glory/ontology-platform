"""Object attachment upload/list/download/delete endpoints."""

from __future__ import annotations

from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, File, Query, UploadFile
from fastapi.responses import FileResponse

from odp_api.dependencies import AttachmentServiceDep, PrincipalDep
from odp_api.errors import ERROR_RESPONSES, ApiError

router = APIRouter(
    prefix="/api/v1",
    tags=["attachments"],
    responses=ERROR_RESPONSES,
)


@router.get("/projects/{project_id}/objects/{object_type}/{primary_key}/attachments")
def list_attachments(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    principal: PrincipalDep,
    service: AttachmentServiceDep,
) -> dict[str, Any]:
    return {
        "items": service.list(project_id, object_type, primary_key, principal)
    }


@router.post(
    "/projects/{project_id}/objects/{object_type}/{primary_key}/attachments",
    status_code=201,
)
def upload_attachment(
    project_id: UUID,
    object_type: str,
    primary_key: str,
    file: Annotated[UploadFile, File()],
    principal: PrincipalDep,
    service: AttachmentServiceDep,
) -> dict[str, Any]:
    content = file.file.read()
    try:
        return service.upload(
            project_id,
            object_type,
            primary_key,
            file.filename or "attachment",
            file.content_type or "application/octet-stream",
            content,
            principal,
        )
    except ValueError as error:
        raise ApiError("ATTACHMENT_INVALID", str(error), status_code=400) from error


@router.get("/projects/{project_id}/attachments/{attachment_id}")
def download_attachment(
    project_id: UUID,
    attachment_id: UUID,
    principal: PrincipalDep,
    service: AttachmentServiceDep,
    inline: Annotated[
        bool,
        Query(description="Serve inline in the browser instead of forcing a download."),
    ] = False,
) -> FileResponse:
    row, path = service.download(project_id, attachment_id, principal)
    return FileResponse(
        path,
        media_type=row.content_type,
        filename=row.filename,
        content_disposition_type="inline" if inline else "attachment",
    )


@router.delete("/projects/{project_id}/attachments/{attachment_id}", status_code=204)
def delete_attachment(
    project_id: UUID,
    attachment_id: UUID,
    principal: PrincipalDep,
    service: AttachmentServiceDep,
) -> None:
    service.delete(project_id, attachment_id, principal)
