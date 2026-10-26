"""Demo seed: create Acme, install the retail template, and publish v1."""

from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_core.ontology import ValidationIssue, template_warnings
from odp_db.models import Project, Tenant
from odp_db.ontology_service import DraftNotFound, OntologyService

DEFAULT_TENANT_SLUG = "acme"
DEFAULT_TENANT_NAME = "Acme Retail"
DEFAULT_PROJECT_SLUG = "retail-supply-chain"
DEFAULT_PROJECT_NAME = "Retail Supply Chain"
DEFAULT_TEMPLATE = "retail-supply-chain"


@dataclass(frozen=True, slots=True)
class SeedResult:
    tenant_slug: str
    project_slug: str
    ontology_version: int
    created_ontology: bool
    template_warnings: tuple[ValidationIssue, ...] = ()


def seed_demo(
    session: Session,
    *,
    tenant_slug: str = DEFAULT_TENANT_SLUG,
    tenant_name: str = DEFAULT_TENANT_NAME,
    project_slug: str = DEFAULT_PROJECT_SLUG,
    project_name: str = DEFAULT_PROJECT_NAME,
    template: str = DEFAULT_TEMPLATE,
) -> SeedResult:
    """Ensure the demo tenant/project exists and has a published ontology.

    The operation is idempotent: an existing published ontology is left alone.
    A pre-existing draft is published as-is; otherwise the built-in template is
    installed first.
    """

    tenant = session.scalar(select(Tenant).where(Tenant.slug == tenant_slug))
    if tenant is None:
        tenant = Tenant(slug=tenant_slug, name=tenant_name)
        session.add(tenant)
        session.flush()

    project = session.scalar(
        select(Project).where(
            Project.tenant_id == tenant.id,
            Project.slug == project_slug,
        )
    )
    if project is None:
        project = Project(
            tenant_id=tenant.id,
            slug=project_slug,
            name=project_name,
        )
        session.add(project)
        session.flush()

    session.commit()

    tenant_id = tenant.id
    project_id = project.id
    principal = Principal(
        subject="development-seed",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=tenant_id,
        display_name="Development Seed",
    )
    service = OntologyService(session)

    published = service.get_published(project_id, principal)
    if published is not None:
        return SeedResult(
            tenant_slug=tenant_slug,
            project_slug=project_slug,
            ontology_version=published.version,
            created_ontology=False,
        )

    try:
        draft = service.get_draft(project_id, principal)
    except DraftNotFound:
        install = service.install_template(project_id, template, principal)
        draft = install.draft
        warnings = install.validation.warnings
    else:
        warnings = template_warnings(draft.schema_json).warnings

    result = service.publish(project_id, draft.revision, principal)
    return SeedResult(
        tenant_slug=tenant_slug,
        project_slug=project_slug,
        ontology_version=result.published.version,
        created_ontology=True,
        template_warnings=tuple(warnings),
    )
