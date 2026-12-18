"""Governed knowledge pages with agent feedback and draft contribution (E1).

Agents can retrieve certified business definitions, report which knowledge was
useful, and contribute new definitions as **drafts**. Drafts never enter the
published ontology until a human reviews and certifies them through the
existing draft/publish flow. All operations are audited.
"""

from __future__ import annotations

import copy
import re
import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MANAGER_ROLES, MEMBER_ROLES
from odp_core.ids import uuid7
from odp_db.models import AuditEvent, OntologyFeedback, OntologyVersion, Project
from odp_db.ontology_service import OntologyService

_API_NAME = re.compile(r"^[a-z][A-Za-z0-9]*$")
_MAX_BODY = 4_000


class KnowledgePageError(ValueError):
    code = "KNOWLEDGE_PAGE_ERROR"
    status_code = 400

    def __init__(self, message: str, details: list[dict[str, Any]] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or []


class KnowledgePageNotFound(KnowledgePageError):
    code = "KNOWLEDGE_PAGE_NOT_FOUND"
    status_code = 404


def _view(page: dict[str, Any]) -> dict[str, Any]:
    return {
        "apiName": page.get("apiName"),
        "displayName": page.get("displayName"),
        "body": page.get("body"),
        "synonyms": list(page.get("synonyms") or []),
        "source": page.get("source"),
        "sourceRefs": list(page.get("sourceRefs") or []),
        "status": page.get("status"),
        "certifiedBy": page.get("certifiedBy"),
    }


class KnowledgePageService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise KnowledgePageNotFound(f"project not found: {project_id}")
        return project

    @staticmethod
    def _pages(version: OntologyVersion) -> list[dict[str, Any]]:
        spec = (version.schema_json or {}).get("spec") or {}
        return [
            item
            for item in (spec.get("knowledgePages") or [])
            if isinstance(item, dict) and isinstance(item.get("apiName"), str)
        ]

    def _published(self, project_id: uuid.UUID, principal: Principal) -> OntologyVersion:
        return OntologyService(self.session)._require_published(project_id, principal)

    def list_pages(
        self, project_id: uuid.UUID, principal: Principal, *, include_drafts: bool = False
    ) -> tuple[dict[str, Any], ...]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        pages = self._pages(self._published(project_id, principal))
        if not include_drafts:
            pages = [page for page in pages if page.get("status") == "certified"]
        return tuple(_view(page) for page in pages)

    def search(
        self, project_id: uuid.UUID, query: str, principal: Principal, *, limit: int = 10
    ) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        terms = [term.lower() for term in re.findall(r"[A-Za-z0-9_]+", query or "") if len(term) > 1]
        if not terms:
            return []
        scored: list[tuple[int, dict[str, Any]]] = []
        for page in self._pages(self._published(project_id, principal)):
            if page.get("status") != "certified":
                continue
            haystacks = [
                str(page.get("apiName") or "").lower(),
                str(page.get("displayName") or "").lower(),
                *[str(item).lower() for item in page.get("synonyms") or []],
                str(page.get("body") or "").lower(),
            ]
            score = sum(
                (3 if any(term == item for item in haystacks[:3]) else 1)
                for term in terms
                if any(term in item for item in haystacks)
            )
            if score:
                payload = _view(page)
                payload["score"] = score
                scored.append((score, payload))
        scored.sort(key=lambda item: (-item[0], str(item[1]["apiName"])))
        results = [payload for _, payload in scored[:limit]]
        if results:
            project = self._project(project_id, principal)
            self.session.add(
                AuditEvent(
                    id=uuid7(),
                    tenant_id=project.tenant_id,
                    project_id=project.id,
                    actor_type=(
                        principal.actor_type.value
                        if hasattr(principal.actor_type, "value")
                        else str(principal.actor_type)
                    ),
                    actor_id=principal.actor_id,
                    event_type="ontology.page_retrieved",
                    resource_type="knowledge_page",
                    resource_id=str(results[0]["apiName"]),
                    event_metadata={"pages": [item["apiName"] for item in results]},
                )
            )
            self.session.commit()
        return results

    def submit_feedback(
        self,
        project_id: uuid.UUID,
        api_name: str,
        useful: bool,
        note: str | None,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        page = next(
            (item for item in self._pages(self._published(project_id, principal)) if item["apiName"] == api_name),
            None,
        )
        if page is None:
            raise KnowledgePageNotFound(f"knowledge page not found: {api_name}")
        row = OntologyFeedback(
            id=uuid7(),
            tenant_id=project.tenant_id,
            project_id=project.id,
            page_api_name=api_name,
            useful=bool(useful),
            note=(note or "")[:1000] or None,
            actor=principal.subject,
        )
        self.session.add(row)
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=(
                    principal.actor_type.value
                    if hasattr(principal.actor_type, "value")
                    else str(principal.actor_type)
                ),
                actor_id=principal.actor_id,
                event_type="ontology.feedback_submitted",
                resource_type="knowledge_page",
                resource_id=api_name,
                after={"useful": bool(useful)},
            )
        )
        self.session.commit()
        totals = self.session.execute(
            select(OntologyFeedback.useful, func.count())
            .where(
                OntologyFeedback.project_id == project.id,
                OntologyFeedback.page_api_name == api_name,
            )
            .group_by(OntologyFeedback.useful)
        ).all()
        counts = {"useful": 0, "not_useful": 0}
        for useful_value, count in totals:
            counts["useful" if useful_value else "not_useful"] = int(count)
        return {"apiName": api_name, "feedback": counts}

    def _edit_draft(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        mutate,  # noqa: ANN001
    ) -> OntologyVersion:
        """Append a knowledge contribution to the draft without elevating roles.

        Agent contributions are reviewable draft content, not ontology
        publication: member role is sufficient, but the pack is still fully
        validated and the revision is bumped for optimistic concurrency.
        """

        draft = self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == project_id,
                OntologyVersion.status == "draft",
            )
        )
        if draft is None:
            raise KnowledgePageError("no ontology draft exists for this project")
        pack = copy.deepcopy(draft.schema_json)
        mutate(pack)
        validation = OntologyService(self.session).validate_pack(pack)
        if not validation.ok:
            raise KnowledgePageError(
                "knowledge page would invalidate the ontology draft: "
                + "; ".join(issue.message for issue in validation.errors[:3])
            )
        current = self.session.scalar(
            select(func.max(OntologyVersion.revision)).where(
                OntologyVersion.project_id == project_id
            )
        )
        draft.schema_json = pack
        draft.revision = int(current or 0) + 1
        self.session.flush()
        return draft

    def create_page(
        self,
        project_id: uuid.UUID,
        *,
        api_name: str,
        display_name: str,
        body: str,
        synonyms: list[str],
        source: str | None,
        source_refs: list[str],
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        if not _API_NAME.fullmatch(api_name):
            raise KnowledgePageError("apiName must be a lowercase camelCase name")
        if not (display_name or "").strip() or not (body or "").strip():
            raise KnowledgePageError("displayName and body are required")
        if len(body) > _MAX_BODY:
            raise KnowledgePageError(f"body exceeds {_MAX_BODY} characters")
        page = {
            "apiName": api_name,
            "displayName": display_name.strip(),
            "body": body.strip(),
            "synonyms": [str(item) for item in synonyms if isinstance(item, str)][:50],
            "source": (source or principal.subject)[:255],
            "sourceRefs": [str(item) for item in source_refs if isinstance(item, str)][:50],
            "status": "draft",
        }

        def mutate(pack: dict[str, Any]) -> None:
            spec = pack.setdefault("spec", {})
            pages = [item for item in (spec.get("knowledgePages") or []) if isinstance(item, dict)]
            if any(item.get("apiName") == api_name for item in pages):
                raise KnowledgePageError(f"knowledge page already exists: {api_name}")
            pages.append(page)
            spec["knowledgePages"] = pages

        self._edit_draft(project_id, principal, mutate)
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=(
                    principal.actor_type.value
                    if hasattr(principal.actor_type, "value")
                    else str(principal.actor_type)
                ),
                actor_id=principal.actor_id,
                event_type="ontology.page_draft_created",
                resource_type="knowledge_page",
                resource_id=api_name,
                after=_view(page),
            )
        )
        self.session.commit()
        return _view(page)

    def certify_page(
        self, project_id: uuid.UUID, api_name: str, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MANAGER_ROLES)
        project = self._project(project_id, principal)
        certified: dict[str, Any] = {}

        def mutate(pack: dict[str, Any]) -> None:
            nonlocal certified
            spec = pack.setdefault("spec", {})
            pages = [item for item in (spec.get("knowledgePages") or []) if isinstance(item, dict)]
            target = next((item for item in pages if item.get("apiName") == api_name), None)
            if target is None:
                raise KnowledgePageNotFound(f"knowledge page not found in draft: {api_name}")
            target["status"] = "certified"
            target["certifiedBy"] = principal.subject
            certified = _view(target)

        self._edit_draft(project_id, principal, mutate)
        self.session.add(
            AuditEvent(
                id=uuid7(),
                tenant_id=project.tenant_id,
                project_id=project.id,
                actor_type=(
                    principal.actor_type.value
                    if hasattr(principal.actor_type, "value")
                    else str(principal.actor_type)
                ),
                actor_id=principal.actor_id,
                event_type="ontology.page_certified",
                resource_type="knowledge_page",
                resource_id=api_name,
                after={"certifiedBy": principal.subject},
            )
        )
        self.session.commit()
        return certified
