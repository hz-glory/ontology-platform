"""Deterministic golden evaluations for the project agent (D6-T4).

The harness runs a YAML suite of prompts through the real agent tool loop and
checks observable run facts: tool choice, object type, citation prefixes,
proposal creation, and terminal error codes. It is deliberately model-agnostic:
the CLI routes traffic to the deterministic mock provider so results are stable
in CI and on a laptop without model credentials.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from odp_core.auth import Principal
from odp_core.ontology import load_document
from odp_db.agent_service import (
    AgentGuardrailViolation,
    AgentRunView,
    AgentService,
)
from odp_db.model_gateway import (
    MockModelProvider,
    ModelDisabled,
    ModelGateway,
    ModelResponse,
    ModelSettings,
)
from odp_db.models import AgentThread
from odp_db.ontology_service import OntologyServiceError

_SUPPORTED_STATUSES = frozenset({"succeeded", "failed"})

DEFAULT_SUITE_PATH = (
    Path(__file__).resolve().parents[3] / "schema" / "examples" / "agent-eval.retail.yaml"
)


def default_suite_path() -> Path:
    return DEFAULT_SUITE_PATH


class AgentEvalError(ValueError):
    """Raised when an evaluation suite is malformed."""


@dataclass(frozen=True, slots=True)
class AgentEvalCase:
    """One golden prompt and its expected observable outcomes."""

    case_id: str
    message: str
    description: str | None = None
    expected_tool: str | None = None
    expected_object_type: str | None = None
    expected_citation_prefix: str | None = None
    expect_proposal: bool | None = None
    expected_status: str = "succeeded"
    expected_error_code: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.case_id,
            "description": self.description,
            "message": self.message,
            "expectedTool": self.expected_tool,
            "expectedObjectType": self.expected_object_type,
            "expectedCitationPrefix": self.expected_citation_prefix,
            "expectProposal": self.expect_proposal,
            "expectedStatus": self.expected_status,
            "expectedErrorCode": self.expected_error_code,
        }


@dataclass(frozen=True, slots=True)
class AgentEvalSuite:
    name: str
    description: str
    cases: tuple[AgentEvalCase, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "cases": [case.to_dict() for case in self.cases],
        }


@dataclass(frozen=True, slots=True)
class AgentEvalResult:
    case_id: str
    passed: bool
    failures: tuple[str, ...]
    run_id: str | None
    status: str | None
    error_code: str | None
    tool_names: tuple[str, ...]
    citation_keys: tuple[str, ...]
    proposal_count: int
    content: str
    duration_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.case_id,
            "passed": self.passed,
            "failures": list(self.failures),
            "runId": self.run_id,
            "status": self.status,
            "errorCode": self.error_code,
            "toolNames": list(self.tool_names),
            "citationKeys": list(self.citation_keys),
            "proposalCount": self.proposal_count,
            "content": self.content,
            "durationMs": self.duration_ms,
        }


@dataclass(frozen=True, slots=True)
class AgentEvalReport:
    suite: str
    results: tuple[AgentEvalResult, ...]
    thread_ids: tuple[uuid.UUID, ...] = field(default_factory=tuple)

    @property
    def total(self) -> int:
        return len(self.results)

    @property
    def passed(self) -> int:
        return sum(1 for result in self.results if result.passed)

    @property
    def failed(self) -> int:
        return self.total - self.passed

    @property
    def ok(self) -> bool:
        return self.failed == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "suite": self.suite,
            "ok": self.ok,
            "total": self.total,
            "passed": self.passed,
            "failed": self.failed,
            "results": [result.to_dict() for result in self.results],
        }


def load_agent_eval_suite(path: str | Path) -> AgentEvalSuite:
    """Load and validate one YAML/JSON evaluation suite."""

    source = Path(path)
    document = load_document(source)
    if not isinstance(document, Mapping):
        raise AgentEvalError(f"{source}: suite must be an object")
    metadata = document.get("metadata") or {}
    if metadata and not isinstance(metadata, Mapping):
        raise AgentEvalError(f"{source}: metadata must be an object")
    suite_name = _optional_str(metadata, "name", source) or source.stem
    description = _optional_str(metadata, "description", source) or ""

    raw_cases = document.get("cases")
    if not isinstance(raw_cases, list) or not raw_cases:
        raise AgentEvalError(f"{source}: cases must be a non-empty list")

    cases: list[AgentEvalCase] = []
    seen: set[str] = set()
    for index, raw_case in enumerate(raw_cases, start=1):
        if not isinstance(raw_case, Mapping):
            raise AgentEvalError(f"{source}: case {index} must be an object")
        case = _parse_case(raw_case, source, index)
        if case.case_id in seen:
            raise AgentEvalError(f"{source}: duplicate case id {case.case_id!r}")
        seen.add(case.case_id)
        cases.append(case)
    return AgentEvalSuite(name=suite_name, description=description, cases=tuple(cases))


def run_agent_eval_suite(
    service: AgentService,
    project_id: uuid.UUID,
    principal: Principal,
    suite: AgentEvalSuite,
) -> AgentEvalReport:
    """Run every case on a fresh thread and return the observations."""

    thread_ids: list[uuid.UUID] = []
    results: list[AgentEvalResult] = []
    try:
        for case in suite.cases:
            result, thread_id = _run_case(service, project_id, principal, case)
            results.append(result)
            thread_ids.append(thread_id)
    except Exception:
        service.session.rollback()
        cleanup_eval_threads(service.session, thread_ids)
        raise
    return AgentEvalReport(
        suite=suite.name,
        results=tuple(results),
        thread_ids=tuple(thread_ids),
    )


def cleanup_eval_threads(session: Session, thread_ids: Sequence[uuid.UUID]) -> int:
    """Delete threads created by the harness and their cascaded run rows."""

    if not thread_ids:
        return 0
    result = session.execute(delete(AgentThread).where(AgentThread.id.in_(thread_ids)))
    session.commit()
    return int(getattr(result, "rowcount", 0) or 0)


class DeterministicEvalGateway(ModelGateway):
    """Route every completion to the mock provider, ignoring provider secrets.

    Project settings still control ``enabled``, step limits, and token budgets,
    but the provider choice is pinned so a golden suite never depends on network
    access or model randomness.
    """

    def __init__(self) -> None:
        super().__init__()
        self._mock = MockModelProvider()

    def complete(
        self,
        settings: ModelSettings,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        on_token: Any | None = None,
    ) -> ModelResponse:
        if not settings.enabled:
            raise ModelDisabled("project model configuration is disabled")
        return self._mock.complete(settings, messages, tools)


def _run_case(
    service: AgentService,
    project_id: uuid.UUID,
    principal: Principal,
    case: AgentEvalCase,
) -> tuple[AgentEvalResult, uuid.UUID]:
    started = time.perf_counter()
    thread = service.create_thread(project_id, f"eval: {case.case_id}", principal)
    run: AgentRunView | None = None
    raised: OntologyServiceError | None = None
    content = ""

    try:
        turn = service.send_message(project_id, thread.id, case.message, principal)
        run = turn.run
        content = turn.assistant_message.content or ""
    except AgentGuardrailViolation as exc:
        raised = exc
        if exc.run_id is not None:
            run = service.get_run(project_id, exc.run_id, principal)
    except OntologyServiceError as exc:
        raised = exc

    duration_ms = max(0, int((time.perf_counter() - started) * 1000))
    result = evaluate_agent_run(case, run, raised, content, duration_ms)
    return result, thread.id


def evaluate_agent_run(
    case: AgentEvalCase,
    run: AgentRunView | None,
    raised: OntologyServiceError | None,
    content: str,
    duration_ms: int,
) -> AgentEvalResult:
    """Score one observed run against a case's expectations."""

    failures: list[str] = []
    status = run.status if run is not None else ("failed" if raised is not None else None)
    error_code = None
    if run is not None and run.error:
        error_code = _string_or_none(run.error.get("code"))
    if error_code is None and raised is not None:
        error_code = raised.code
    tool_names = tuple(
        str(trace.get("tool"))
        for trace in (run.tool_calls if run is not None else [])
        if isinstance(trace, Mapping) and trace.get("tool")
    )
    citations = list(run.citations) if run is not None else []
    citation_keys = tuple(
        str(citation.get("primaryKey"))
        for citation in citations
        if isinstance(citation, Mapping) and citation.get("primaryKey")
    )
    proposal_count = len(run.proposals) if run is not None else 0

    if status != case.expected_status:
        failures.append(f"status expected {case.expected_status!r}, got {status!r}")
    if case.expected_error_code is not None and error_code != case.expected_error_code:
        failures.append(
            f"errorCode expected {case.expected_error_code!r}, got {error_code!r}"
        )
    if case.expected_tool is not None and case.expected_tool not in tool_names:
        failures.append(f"tool {case.expected_tool!r} was not called")
    if case.expected_object_type is not None:
        observed_types = {
            str(citation.get("objectType"))
            for citation in citations
            if isinstance(citation, Mapping) and citation.get("objectType")
        }
        for trace in run.tool_calls if run is not None else []:
            if not isinstance(trace, Mapping):
                continue
            arguments = trace.get("arguments")
            if isinstance(arguments, Mapping) and arguments.get("objectType"):
                observed_types.add(str(arguments["objectType"]))
        if case.expected_object_type not in observed_types:
            failures.append(
                f"objectType {case.expected_object_type!r} was not observed"
            )
    if case.expected_citation_prefix is not None and not any(
        key.startswith(case.expected_citation_prefix) for key in citation_keys
    ):
        failures.append(
            f"no citation starts with {case.expected_citation_prefix!r}"
        )
    has_proposal = proposal_count > 0
    if case.expect_proposal is not None and has_proposal != case.expect_proposal:
        failures.append(
            f"proposal expected {case.expect_proposal}, got {has_proposal}"
        )

    return AgentEvalResult(
        case_id=case.case_id,
        passed=not failures,
        failures=tuple(failures),
        run_id=str(run.id) if run is not None else None,
        status=status,
        error_code=error_code,
        tool_names=tool_names,
        citation_keys=citation_keys,
        proposal_count=proposal_count,
        content=content,
        duration_ms=duration_ms,
    )


def _parse_case(
    raw: Mapping[str, Any],
    source: Path,
    index: int,
) -> AgentEvalCase:
    case_id = _required_str(raw, "id", source, index)
    message = _required_str(raw, "message", source, index)
    expected_status = _optional_str(raw, "expectedStatus", source) or "succeeded"
    if expected_status not in _SUPPORTED_STATUSES:
        raise AgentEvalError(
            f"{source}: case {case_id!r} expectedStatus must be one of "
            f"{sorted(_SUPPORTED_STATUSES)}"
        )
    expect_proposal = raw.get("expectProposal")
    if expect_proposal is not None and not isinstance(expect_proposal, bool):
        raise AgentEvalError(f"{source}: case {case_id!r} expectProposal must be a boolean")
    expected_error_code = _optional_str(raw, "expectedErrorCode", source)
    if expected_status == "succeeded" and expected_error_code is not None:
        raise AgentEvalError(
            f"{source}: case {case_id!r} cannot expect an error code on success"
        )
    return AgentEvalCase(
        case_id=case_id,
        message=message,
        description=_optional_str(raw, "description", source),
        expected_tool=_optional_str(raw, "expectedTool", source),
        expected_object_type=_optional_str(raw, "expectedObjectType", source),
        expected_citation_prefix=_optional_str(raw, "expectedCitationPrefix", source),
        expect_proposal=expect_proposal,
        expected_status=expected_status,
        expected_error_code=expected_error_code,
    )


def _required_str(
    raw: Mapping[str, Any],
    key: str,
    source: Path,
    index: int,
) -> str:
    value = raw.get(key)
    if not isinstance(value, str) or not value.strip():
        raise AgentEvalError(f"{source}: case {index} requires a non-empty {key!r}")
    return value.strip()


def _optional_str(
    raw: Mapping[str, Any],
    key: str,
    source: Path,
) -> str | None:
    value = raw.get(key)
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise AgentEvalError(f"{source}: {key!r} must be a non-empty string")
    return value.strip()


def _string_or_none(value: Any) -> str | None:
    return str(value) if value else None
