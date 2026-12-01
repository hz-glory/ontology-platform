"""Project model configuration and agent conversation endpoints."""

from __future__ import annotations

import json
import queue
import threading
from collections.abc import Generator
from queue import SimpleQueue
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Query, Response
from fastapi.responses import StreamingResponse

from odp_api.agent_schemas import (
    AgentEvalReportResponse,
    AgentMessageCreateRequest,
    AgentMessageResponse,
    AgentRunListResponse,
    AgentRunResponse,
    AgentThreadArchiveRequest,
    AgentThreadCreateRequest,
    AgentThreadDetailResponse,
    AgentThreadListResponse,
    AgentThreadRenameRequest,
    AgentThreadResponse,
    AgentTurnResponse,
    ModelConfigResponse,
    ModelConfigUpdateRequest,
    ModelUsageResponse,
)
from odp_api.dependencies import AgentServiceDep, PrincipalDep, SessionDep, ZeroAllowedRevision
from odp_api.errors import ERROR_RESPONSES
from odp_db.agent_eval import (
    DeterministicEvalGateway,
    cleanup_eval_threads,
    default_suite_path,
    load_agent_eval_suite,
    run_agent_eval_suite,
)
from odp_db.agent_service import (
    AgentMessageView,
    AgentRunView,
    AgentService,
    AgentThreadView,
    AgentTurnResult,
    ModelConfigPatch,
)

router = APIRouter(
    prefix="/api/v1",
    tags=["agent"],
    responses=ERROR_RESPONSES,
)


@router.get(
    "/projects/{project_id}/model-config",
    response_model=ModelConfigResponse,
)
def get_model_config_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: AgentServiceDep,
    response: Response,
) -> ModelConfigResponse:
    view = service.get_model_config(project_id, principal)
    _set_revision_etag(response, view.revision)
    return ModelConfigResponse(**view.to_dict())


@router.put(
    "/projects/{project_id}/model-config",
    response_model=ModelConfigResponse,
)
def update_model_config_endpoint(
    project_id: UUID,
    body: ModelConfigUpdateRequest,
    revision: ZeroAllowedRevision,
    principal: PrincipalDep,
    service: AgentServiceDep,
    response: Response,
) -> ModelConfigResponse:
    patch = ModelConfigPatch(**body.model_dump(exclude_unset=True))
    view = service.update_model_config(
        project_id,
        patch,
        principal,
        expected_revision=revision,
    )
    _set_revision_etag(response, view.revision)
    return ModelConfigResponse(**view.to_dict())


@router.get(
    "/projects/{project_id}/model-usage",
    response_model=ModelUsageResponse,
)
def model_usage_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: AgentServiceDep,
    days: Annotated[int, Query(ge=1, le=365)] = 30,
) -> ModelUsageResponse:
    return ModelUsageResponse(**service.model_usage(project_id, principal, days=days).to_dict())


@router.post(
    "/projects/{project_id}/agent/eval/run",
    response_model=AgentEvalReportResponse,
)
def run_agent_eval_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    session: SessionDep,
) -> AgentEvalReportResponse:
    suite = load_agent_eval_suite(default_suite_path())
    eval_service = AgentService(session, gateway=DeterministicEvalGateway())
    report = run_agent_eval_suite(eval_service, project_id, principal, suite)
    payload = report.to_dict()
    cleanup_eval_threads(session, report.thread_ids)
    return AgentEvalReportResponse(**payload)


@router.get(
    "/projects/{project_id}/agent/threads",
    response_model=AgentThreadListResponse,
)
def list_agent_threads_endpoint(
    project_id: UUID,
    principal: PrincipalDep,
    service: AgentServiceDep,
    include_archived: Annotated[
        bool, Query(alias="includeArchived", description="Include archived threads.")
    ] = False,
) -> AgentThreadListResponse:
    threads = service.list_threads(
        project_id, principal, include_archived=include_archived
    )
    return AgentThreadListResponse(items=[_thread_response(item) for item in threads])


@router.post(
    "/projects/{project_id}/agent/threads",
    response_model=AgentThreadResponse,
)
def create_agent_thread_endpoint(
    project_id: UUID,
    body: AgentThreadCreateRequest,
    principal: PrincipalDep,
    service: AgentServiceDep,
) -> AgentThreadResponse:
    view = service.create_thread(project_id, body.title, principal)
    return _thread_response(view)


@router.patch("/projects/{project_id}/agent/threads/{thread_id}")
def rename_agent_thread_endpoint(
    project_id: UUID,
    thread_id: UUID,
    body: AgentThreadRenameRequest,
    principal: PrincipalDep,
    service: AgentServiceDep,
) -> AgentThreadResponse:
    return _thread_response(
        service.rename_thread(project_id, thread_id, body.title, principal)
    )


@router.post("/projects/{project_id}/agent/threads/{thread_id}/archive")
def archive_agent_thread_endpoint(
    project_id: UUID,
    thread_id: UUID,
    body: AgentThreadArchiveRequest | None,
    principal: PrincipalDep,
    service: AgentServiceDep,
) -> AgentThreadResponse:
    return _thread_response(
        service.archive_thread(
            project_id, thread_id, principal, archive=body.archive if body else True
        )
    )


@router.get("/projects/{project_id}/agent/threads/{thread_id}/runs")
def list_agent_thread_runs_endpoint(
    project_id: UUID,
    thread_id: UUID,
    principal: PrincipalDep,
    service: AgentServiceDep,
) -> AgentRunListResponse:
    runs = service.list_thread_runs(project_id, thread_id, principal)
    return AgentRunListResponse(items=[_run_response(run) for run in runs])


@router.get(
    "/projects/{project_id}/agent/threads/{thread_id}",
    response_model=AgentThreadDetailResponse,
)
def get_agent_thread_endpoint(
    project_id: UUID,
    thread_id: UUID,
    principal: PrincipalDep,
    service: AgentServiceDep,
) -> AgentThreadDetailResponse:
    detail = service.get_thread(project_id, thread_id, principal)
    return AgentThreadDetailResponse(
        thread=_thread_response(detail.thread),
        messages=[_message_response(item) for item in detail.messages],
    )


@router.post(
    "/projects/{project_id}/agent/threads/{thread_id}/messages",
    response_model=AgentTurnResponse,
)
def send_agent_message_endpoint(
    project_id: UUID,
    thread_id: UUID,
    body: AgentMessageCreateRequest,
    principal: PrincipalDep,
    service: AgentServiceDep,
) -> AgentTurnResponse:
    result = service.send_message(project_id, thread_id, body.content, principal)
    return _turn_response(result)


@router.get(
    "/projects/{project_id}/agent/runs/{run_id}",
    response_model=AgentRunResponse,
)
def get_agent_run_endpoint(
    project_id: UUID,
    run_id: UUID,
    principal: PrincipalDep,
    service: AgentServiceDep,
) -> AgentRunResponse:
    return _run_response(service.get_run(project_id, run_id, principal))


@router.post(
    "/projects/{project_id}/agent/threads/{thread_id}/messages/stream",
    tags=["agent"],
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
def stream_agent_message_endpoint(
    project_id: UUID,
    thread_id: UUID,
    body: AgentMessageCreateRequest,
    principal: PrincipalDep,
    service: AgentServiceDep,
    session: SessionDep,
) -> StreamingResponse:
    """Stream one agent turn as Server-Sent Events.

    Auth, thread, model-configuration, and guardrail failures are validated up
    front and return structured JSON errors. Everything after that is emitted
    as ``event: <type>`` / ``data: <json>`` frames; the turn keeps running in a
    worker thread even if the client disconnects, so the run is always
    persisted.
    """

    service.prepare_send(project_id, thread_id, body.content, principal)

    def event_stream() -> Generator[str, None, None]:
        events: SimpleQueue[dict[str, Any] | None] = SimpleQueue()

        def worker() -> None:
            try:
                service.send_message(
                    project_id,
                    thread_id,
                    body.content,
                    principal,
                    event_sink=events.put,
                )
            except Exception as exc:  # noqa: BLE001 - terminal SSE error frame
                events.put(
                    {
                        "type": "error",
                        "errorCode": getattr(exc, "code", None) or "AGENT_RUN_FAILED",
                        "message": getattr(exc, "message", None) or str(exc),
                    }
                )
            finally:
                events.put(None)

        thread = threading.Thread(target=worker, name="agent-turn-stream", daemon=True)
        thread.start()
        try:
            while True:
                try:
                    event = events.get(timeout=_STREAM_POLL_SECONDS)
                except queue.Empty:
                    if not thread.is_alive():
                        break
                    continue
                if event is None:
                    break
                yield _sse_frame(event)
        finally:
            # The worker keeps running the turn even on client disconnect so
            # the run always reaches its final persisted state.
            thread.join()
            while True:
                try:
                    if events.get_nowait() is None:
                        break
                except queue.Empty:
                    break

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


_STREAM_POLL_SECONDS = 5


def _sse_frame(event: dict[str, Any]) -> str:
    name = str(event.get("type") or "message")
    return f"event: {name}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"


def _thread_response(view: AgentThreadView) -> AgentThreadResponse:
    return AgentThreadResponse(**view.to_dict())


def _message_response(view: AgentMessageView) -> AgentMessageResponse:
    return AgentMessageResponse(**view.to_dict())


def _run_response(view: AgentRunView) -> AgentRunResponse:
    return AgentRunResponse(**view.to_dict())


def _turn_response(result: AgentTurnResult) -> AgentTurnResponse:
    return AgentTurnResponse(
        thread=_thread_response(result.thread),
        run=_run_response(result.run),
        user_message=_message_response(result.user_message),
        assistant_message=_message_response(result.assistant_message),
        citations=[dict(item) for item in result.citations],
        proposals=[dict(item) for item in result.proposals],
    )


def _set_revision_etag(response: Response, revision: int) -> None:
    response.headers["ETag"] = f'"{revision}"'
