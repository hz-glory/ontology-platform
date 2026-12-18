"""Ontology health and knowledge-gap insights for FDE stewards (E3).

All signals are derived from existing audit and feedback records; the service
is read-only and never changes the ontology. Citation counts are usage signals,
not correctness judgments - they are shown next to golden-eval accuracy.
"""

from __future__ import annotations

import uuid
from collections import Counter
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES
from odp_db.models import AuditEvent, OntologyFeedback, OntologyVersion, Project
from odp_db.ontology_service import OntologyService

CITATION_EVENT = "ontology.page_retrieved"
FEEDBACK_EVENT = "ontology.feedback_submitted"


class OntologyHealthService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def report(self, project_id: uuid.UUID, principal: Principal) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        project = self.session.scalar(select(Project).where(Project.id == project_id))
        if project is None or (principal.tenant_id and project.tenant_id != principal.tenant_id):
            raise ValueError(f"project not found: {project_id}")

        published = OntologyService(self.session)._require_published(project_id, principal)
        draft = self.session.scalar(
            select(OntologyVersion).where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == "draft",
            )
        )
        source = draft or published
        spec = source.schema_json.get("spec") or {}
        pages = [
            item
            for item in (spec.get("knowledgePages") or [])
            if isinstance(item, dict) and isinstance(item.get("apiName"), str)
        ]
        certified = [page for page in pages if page.get("status") == "certified"]
        drafts = [page for page in pages if page.get("status") == "draft"]
        concepts = [
            item
            for item in (spec.get("semanticConcepts") or [])
            if isinstance(item, dict) and isinstance(item.get("apiName"), str)
        ]

        citations: Counter[str] = Counter()
        events = self.session.scalars(
            select(AuditEvent).where(
                AuditEvent.project_id == project.id,
                AuditEvent.event_type == CITATION_EVENT,
            )
        ).all()
        for event in events:
            metadata = event.event_metadata or {}
            names = metadata.get("pages") if isinstance(metadata, dict) else None
            if isinstance(names, list):
                citations.update(str(name) for name in names)

        feedback_rows = self.session.execute(
            select(
                OntologyFeedback.page_api_name,
                OntologyFeedback.useful,
            ).where(OntologyFeedback.project_id == project.id)
        ).all()
        useful: Counter[str] = Counter()
        not_useful: Counter[str] = Counter()
        for api_name, is_useful in feedback_rows:
            (useful if is_useful else not_useful)[str(api_name)] += 1

        page_stats = [
            {
                "apiName": page["apiName"],
                "displayName": page.get("displayName"),
                "status": page.get("status"),
                "citations": citations.get(str(page["apiName"]), 0),
                "useful": useful.get(str(page["apiName"]), 0),
                "notUseful": not_useful.get(str(page["apiName"]), 0),
            }
            for page in sorted(pages, key=lambda item: str(item["apiName"]))
        ]

        unreferenced = [
            item["apiName"] for item in page_stats if item["status"] == "certified" and item["citations"] == 0
        ]
        ignored = [name for name, count in useful.items() if count == 0 and not_useful.get(name, 0) > 0]
        suggestions: list[dict[str, Any]] = []
        for name in unreferenced[:10]:
            suggestions.append(
                {
                    "kind": "low_usage",
                    "target": name,
                    "reason": "认证知识从未被 agent 检索到",
                }
            )
        for name in ignored[:10]:
            suggestions.append(
                {
                    "kind": "negative_feedback",
                    "target": name,
                    "reason": "收到否定反馈且无正面反馈",
                }
            )
        for draft_page in drafts[:10]:
            suggestions.append(
                {
                    "kind": "draft_review",
                    "target": draft_page["apiName"],
                    "reason": "待审阅的知识草稿",
                }
            )
        if not concepts:
            suggestions.append(
                {"kind": "missing_concepts", "target": "semanticConcepts", "reason": "本体未声明业务概念词条"}
            )

        return {
            "projectId": str(project.id),
            "publishedVersion": published.version,
            "summary": {
                "certifiedPages": len(certified),
                "draftPages": len(drafts),
                "semanticConcepts": len(concepts),
                "retrievals": sum(citations.values()),
                "feedback": sum(useful.values()) + sum(not_useful.values()),
            },
            "pages": page_stats,
            "suggestions": suggestions,
            "note": "引用次数代表使用量，不代表正确性；请与 golden eval 准确率并列解读。",
        }
