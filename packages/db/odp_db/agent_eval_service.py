"""Persisted eval experiments and cross-version comparison."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import MEMBER_ROLES
from odp_core.ids import uuid7
from odp_db.agent_eval import (
    AgentEvalError,
    AgentEvalSuite,
    DeterministicEvalGateway,
    cleanup_eval_threads,
    default_suite_path,
    load_agent_eval_suite,
    run_agent_eval_suite,
)
from odp_db.agent_service import AgentService
from odp_db.models import AgentEvalExperiment, Project, ProjectModelConfig
from odp_db.ontology_service import OntologyService, OntologyServiceError, ProjectNotFound

_SUITE_DIR = Path(__file__).resolve().parents[2].parent / "schema" / "examples"


class EvalExperimentNotFound(OntologyServiceError):
    code = "EVAL_EXPERIMENT_NOT_FOUND"
    status_code = 404

    def __init__(self, experiment_id: uuid.UUID) -> None:
        super().__init__(
            "eval experiment not found",
            details=[{"experimentId": str(experiment_id)}],
        )


def _suite_path(name: str) -> Path:
    if name == "retail-supply-chain":
        return default_suite_path()
    candidate = (_SUITE_DIR / f"agent-eval.{name}.yaml").resolve()
    if not candidate.is_file():
        raise AgentEvalError(f"unknown eval suite: {name}")
    return candidate


class AgentEvalService:
    """Run golden eval suites and keep comparable experiment records."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        return project

    def _experiment(
        self, project_id: uuid.UUID, experiment_id: uuid.UUID, principal: Principal
    ) -> AgentEvalExperiment:
        self._project(project_id, principal)
        row = self.session.scalar(
            select(AgentEvalExperiment).where(
                AgentEvalExperiment.id == experiment_id,
                AgentEvalExperiment.project_id == project_id,
            )
        )
        if row is None:
            raise EvalExperimentNotFound(experiment_id)
        return row

    @staticmethod
    def _view(row: AgentEvalExperiment) -> dict[str, Any]:
        return {
            "id": str(row.id),
            "projectId": str(row.project_id),
            "name": row.name,
            "suite": row.suite,
            "ontologyVersion": row.ontology_version,
            "modelConfig": dict(row.model_config),
            "status": row.status,
            "summary": dict(row.summary),
            "results": list(row.results),
            "baselineId": str(row.baseline_id) if row.baseline_id else None,
            "createdBy": row.created_by,
            "createdAt": row.created_at.isoformat(),
            "finishedAt": row.finished_at.isoformat() if row.finished_at else None,
        }

    def list_experiments(
        self, project_id: uuid.UUID, principal: Principal, *, limit: int = 50
    ) -> list[dict[str, Any]]:
        require_role(principal, MEMBER_ROLES)
        self._project(project_id, principal)
        rows = self.session.scalars(
            select(AgentEvalExperiment)
            .where(AgentEvalExperiment.project_id == project_id)
            .order_by(AgentEvalExperiment.created_at.desc())
            .limit(min(max(limit, 1), 200))
        ).all()
        return [self._view(row) for row in rows]

    def get_experiment(
        self, project_id: uuid.UUID, experiment_id: uuid.UUID, principal: Principal
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        return self._view(self._experiment(project_id, experiment_id, principal))

    def run_experiment(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        suite: str,
        name: str | None = None,
        baseline_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        suite_path = _suite_path(suite)
        suite_config: AgentEvalSuite = load_agent_eval_suite(suite_path)

        ontology = OntologyService(self.session)
        published = ontology.get_published(project.id, principal)
        model_config = self.session.scalar(
            select(ProjectModelConfig).where(ProjectModelConfig.project_id == project.id)
        )
        model_snapshot: dict[str, Any] = {}
        if model_config is not None:
            model_snapshot = {
                "provider": model_config.provider,
                "model": model_config.model,
                "maxSteps": model_config.max_steps,
                "maxOutputTokens": model_config.max_output_tokens,
                "temperature": model_config.temperature,
                "enabled": model_config.enabled,
            }

        service = AgentService(self.session, gateway=DeterministicEvalGateway())
        report = run_agent_eval_suite(service, project.id, principal, suite_config)
        cleanup_eval_threads(self.session, report.thread_ids)

        row = AgentEvalExperiment(
            id=uuid7(),
            tenant_id=project.tenant_id,
            project_id=project.id,
            name=(name or "").strip() or f"{suite} @ {datetime.now(UTC).isoformat()}",
            suite=suite,
            ontology_version=published.version if published else None,
            model_config=model_snapshot,
            status="succeeded",
            summary={
                "suite": report.suite,
                "ok": report.ok,
                "total": report.total,
                "passed": report.passed,
                "failed": report.failed,
            },
            results=[result.to_dict() for result in report.results],
            baseline_id=baseline_id,
            created_by=principal.subject,
            finished_at=datetime.now(UTC),
        )
        self.session.add(row)
        self.session.commit()
        return self._view(row)

    def compare(
        self,
        project_id: uuid.UUID,
        baseline_id: uuid.UUID,
        target_id: uuid.UUID,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        baseline = self._experiment(project_id, baseline_id, principal)
        target = self._experiment(project_id, target_id, principal)

        def by_case(row: AgentEvalExperiment) -> dict[str, dict[str, Any]]:
            return {item["id"]: item for item in row.results}

        left, right = by_case(baseline), by_case(target)
        changed: list[dict[str, Any]] = []
        for case_id in sorted(set(left) | set(right)):
            before, after = left.get(case_id), right.get(case_id)
            if before is None:
                changed.append({"caseId": case_id, "change": "added", "after": after})
            elif after is None:
                changed.append({"caseId": case_id, "change": "removed", "before": before})
            elif before.get("passed") != after.get("passed"):
                changed.append(
                    {
                        "caseId": case_id,
                        "change": "fixed" if after.get("passed") else "regressed",
                        "before": before,
                        "after": after,
                    }
                )
        return {
            "baseline": self._view(baseline),
            "target": self._view(target),
            "changes": changed,
            "summary": {
                "baselinePassed": baseline.summary.get("passed"),
                "targetPassed": target.summary.get("passed"),
                "fixed": len([item for item in changed if item["change"] == "fixed"]),
                "regressed": len([item for item in changed if item["change"] == "regressed"]),
            },
        }
