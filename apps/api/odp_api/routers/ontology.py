"""Ontology draft, version, template, and index endpoints."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal
from uuid import UUID

import yaml
from fastapi import APIRouter, Query, Response, status

from odp_api.dependencies import (
    OntologyServiceDep,
    OptionalRevision,
    PrincipalDep,
    RequiredRevision,
)
from odp_api.errors import ERROR_RESPONSES, ApiError
from odp_api.schemas import (
    ActionTypeIndexResponse,
    ActionTypeListResponse,
    ImportOntologyRequest,
    InstallTemplateRequest,
    LinkTypeIndexResponse,
    LinkTypeListResponse,
    ObjectTypeIndexResponse,
    ObjectTypeListResponse,
    OntologyDiffResponse,
    PublishResponse,
    TemplateInstallResponse,
    TemplateListResponse,
    TemplateResourceRefResponse,
    TemplateSummary,
    ValidationResponse,
    VersionDetail,
    VersionListResponse,
    VersionSummary,
)
from odp_core.auth import require_role
from odp_core.enums import MEMBER_ROLES
from odp_core.ontology import OntologyDiff, ValidationResult, list_templates
from odp_db.models import ActionTypeIndex, LinkTypeIndex, ObjectTypeIndex, OntologyVersion
from odp_db.ontology_service import TemplateInstallResult

router = APIRouter(
    prefix="/api/v1",
    tags=["ontology"],
    responses=ERROR_RESPONSES,
)


@router.get("/templates", response_model=TemplateListResponse)
def list_templates_endpoint(principal: PrincipalDep) -> TemplateListResponse:
    require_role(principal, MEMBER_ROLES)
    return TemplateListResponse(
        templates=[
            TemplateSummary.model_validate(template.to_dict()) for template in list_templates()
        ]
    )


@router.post(
    "/projects/{project_id}/ontology/install-template",
    response_model=TemplateInstallResponse,
)
def install_template_endpoint(
    project_id: UUID,
    body: InstallTemplateRequest,
    revision: OptionalRevision,
    principal: PrincipalDep,
    service: OntologyServiceDep,
    response: Response,
) -> TemplateInstallResponse:
    result = service.install_template(
        project_id,
        body.template,
        principal,
        expected_revision=revision,
        on_conflict=body.on_conflict,
        replace_existing=body.replace_existing,
    )
    _set_revision_etag(response, result.draft.revision)
    return _template_install_response(result)


@router.get("/projects/{project_id}/ontology/draft", response_model=VersionDetail)
def get_draft_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyServiceDep,
    response: Response,
) -> VersionDetail:
    draft = service.get_draft(project_id, principal)
    _set_revision_etag(response, draft.revision)
    return _version_detail(draft)


@router.put("/projects/{project_id}/ontology/draft", response_model=VersionDetail)
def put_draft_endpoint(
    project_id: UUID,
    pack: dict[str, Any],
    revision: RequiredRevision,
    principal: PrincipalDep,
    service: OntologyServiceDep,
    response: Response,
) -> VersionDetail:
    draft = service.put_draft(project_id, pack, revision, principal)
    _set_revision_etag(response, draft.revision)
    return _version_detail(draft)


@router.post(
    "/projects/{project_id}/ontology/draft/validate",
    response_model=ValidationResponse,
)
def validate_draft_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> ValidationResponse:
    return _validation_response(service.validate_draft(project_id, principal))


@router.get(
    "/projects/{project_id}/ontology/draft/diff",
    response_model=OntologyDiffResponse,
)
def diff_draft_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> OntologyDiffResponse:
    return _diff_response(service.diff_draft(project_id, principal))


@router.post(
    "/projects/{project_id}/ontology/draft/publish",
    response_model=PublishResponse,
)
def publish_draft_endpoint(
    project_id: UUID,
    revision: RequiredRevision,
    principal: PrincipalDep,
    service: OntologyServiceDep,
    response: Response,
) -> PublishResponse:
    result = service.publish(project_id, revision, principal)
    _set_revision_etag(response, result.draft.revision)
    return PublishResponse(
        published=_version_detail(result.published),
        draft=_version_detail(result.draft),
        validation=_validation_response(result.validation),
        diff=_diff_response(result.diff),
    )


@router.post(
    "/projects/{project_id}/ontology/draft/discard",
    status_code=status.HTTP_204_NO_CONTENT,
)
def discard_draft_endpoint(
    project_id: UUID,
    revision: RequiredRevision,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> Response:
    service.discard_draft(project_id, revision, principal)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get(
    "/projects/{project_id}/ontology/versions",
    response_model=VersionListResponse,
)
def list_versions_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> VersionListResponse:
    return VersionListResponse(
        versions=[
            _version_summary(version) for version in service.list_versions(project_id, principal)
        ]
    )


@router.get(
    "/projects/{project_id}/ontology/versions/{version}",
    response_model=VersionDetail,
)
def get_version_endpoint(
    project_id: UUID,
    version: int,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> VersionDetail:
    return _version_detail(service.get_version(project_id, version, principal))


@router.post(
    "/projects/{project_id}/ontology/versions/{version}/rollback",
    response_model=VersionDetail,
)
def rollback_version_endpoint(
    project_id: UUID,
    version: int,
    revision: OptionalRevision,
    principal: PrincipalDep,
    service: OntologyServiceDep,
    response: Response,
) -> VersionDetail:
    draft = service.rollback(project_id, version, revision, principal)
    _set_revision_etag(response, draft.revision)
    return _version_detail(draft)


@router.get("/projects/{project_id}/ontology/export")
def export_ontology_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyServiceDep,
    format_: Annotated[Literal["yaml", "json"], Query(alias="format")] = "yaml",
    version: Annotated[int | None, Query(ge=1)] = None,
) -> Response:
    content = service.export_pack(
        project_id,
        principal,
        version=version,
        format=format_,
    )
    media_type = "application/yaml" if format_ == "yaml" else "application/json"
    filename = f"ontology-v{version}.{format_}" if version is not None else f"ontology.{format_}"
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/projects/{project_id}/ontology/import",
    response_model=VersionDetail,
)
def import_ontology_endpoint(
    project_id: UUID,
    body: ImportOntologyRequest,
    revision: OptionalRevision,
    principal: PrincipalDep,
    service: OntologyServiceDep,
    response: Response,
) -> VersionDetail:
    draft = service.import_pack(
        project_id,
        _parse_import(body),
        revision,
        principal,
    )
    _set_revision_etag(response, draft.revision)
    return _version_detail(draft)


@router.get(
    "/projects/{project_id}/object-types",
    response_model=ObjectTypeListResponse,
)
def list_object_types_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> ObjectTypeListResponse:
    return ObjectTypeListResponse(
        object_types=[
            _object_type_response(row) for row in service.list_object_types(project_id, principal)
        ]
    )


@router.get(
    "/projects/{project_id}/object-types/{api_name}",
    response_model=ObjectTypeIndexResponse,
)
def get_object_type_endpoint(
    project_id: UUID,
    api_name: str,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> ObjectTypeIndexResponse:
    return _object_type_response(service.get_object_type(project_id, api_name, principal))


@router.get(
    "/projects/{project_id}/link-types",
    response_model=LinkTypeListResponse,
)
def list_link_types_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> LinkTypeListResponse:
    return LinkTypeListResponse(
        link_types=[
            _link_type_response(row) for row in service.list_link_types(project_id, principal)
        ]
    )


@router.get(
    "/projects/{project_id}/action-types",
    response_model=ActionTypeListResponse,
)
def list_action_types_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> ActionTypeListResponse:
    return ActionTypeListResponse(
        action_types=[
            _action_type_response(row) for row in service.list_action_types(project_id, principal)
        ]
    )


@router.get(
    "/projects/{project_id}/action-types/{api_name}",
    response_model=ActionTypeIndexResponse,
)
def get_action_type_endpoint(
    project_id: UUID,
    api_name: str,
    principal: PrincipalDep,
    service: OntologyServiceDep,
) -> ActionTypeIndexResponse:
    return _action_type_response(service.get_action_type(project_id, api_name, principal))


def _version_summary(row: OntologyVersion) -> VersionSummary:
    return VersionSummary(
        id=row.id,
        version=row.version,
        revision=row.revision,
        status=row.status,
        change_summary=row.change_summary,
        published_at=row.published_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _version_detail(row: OntologyVersion) -> VersionDetail:
    summary = _version_summary(row)
    return VersionDetail(**summary.model_dump(), schema=row.schema_json)


def _validation_response(result: ValidationResult) -> ValidationResponse:
    return ValidationResponse.model_validate(result.to_dict())


def _diff_response(diff: OntologyDiff) -> OntologyDiffResponse:
    return OntologyDiffResponse.model_validate(diff.to_dict())


def _template_install_response(result: TemplateInstallResult) -> TemplateInstallResponse:
    return TemplateInstallResponse(
        template=result.template,
        draft=_version_detail(result.draft),
        validation=_validation_response(result.validation),
        conflicts=[
            TemplateResourceRefResponse.model_validate(ref.to_dict()) for ref in result.conflicts
        ],
        skipped=[
            TemplateResourceRefResponse.model_validate(ref.to_dict()) for ref in result.skipped
        ],
        replaced=result.replaced,
        changed=result.changed,
    )


def _object_type_response(row: ObjectTypeIndex) -> ObjectTypeIndexResponse:
    return ObjectTypeIndexResponse(
        api_name=row.api_name,
        primary_key=row.primary_key,
        title_key=row.title_key,
        config=row.config_json,
    )


def _link_type_response(row: LinkTypeIndex) -> LinkTypeIndexResponse:
    return LinkTypeIndexResponse(
        api_name=row.api_name,
        from_type=row.from_type,
        to_type=row.to_type,
        cardinality=row.cardinality,
        config=row.config_json,
    )


def _action_type_response(row: ActionTypeIndex) -> ActionTypeIndexResponse:
    return ActionTypeIndexResponse(
        api_name=row.api_name,
        target_object_type=row.target_object_type,
        config=row.config_json,
    )


def _set_revision_etag(response: Response, revision: int) -> None:
    response.headers["ETag"] = f'"{revision}"'


def _parse_import(body: ImportOntologyRequest) -> dict[str, Any]:
    try:
        if body.format == "json":
            pack = json.loads(body.content)
        elif body.format == "yaml":
            pack = yaml.safe_load(body.content)
        else:
            try:
                pack = json.loads(body.content)
            except json.JSONDecodeError:
                pack = yaml.safe_load(body.content)
    except (json.JSONDecodeError, yaml.YAMLError) as exc:
        raise ApiError(
            "INVALID_PACK",
            "Import content is not valid YAML or JSON",
            details=[{"reason": str(exc)}],
        ) from exc

    if not isinstance(pack, dict):
        raise ApiError("INVALID_PACK", "Ontology pack must be a JSON object")
    return pack
