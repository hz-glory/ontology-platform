"""Agent streaming (SSE) endpoint tests."""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_agent_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.agent_service import AgentValidationFailed


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal() -> Principal:
    return Principal(
        subject="stream-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )


class FakeAgentService:
    """Replays a scripted event stream, mirroring send_message's contract."""

    def __init__(self, events: list[dict[str, Any]], fail: Exception | None = None) -> None:
        self._events = events
        self._fail = fail
        self.calls: dict[str, Any] = {}

    def prepare_send(
        self,
        project_id: uuid.UUID,
        thread_id: uuid.UUID,
        content: str,
        principal: Principal,
    ) -> None:
        self.calls["prepare"] = {
            "projectId": project_id,
            "threadId": thread_id,
            "content": content,
        }

    def send_message(
        self,
        project_id: uuid.UUID,
        thread_id: uuid.UUID,
        content: str,
        principal: Principal,
        *,
        event_sink: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        self.calls["send"] = {
            "projectId": project_id,
            "threadId": thread_id,
            "content": content,
            "hasSink": event_sink is not None,
        }
        for event in self._events:
            if event_sink is not None:
                event_sink(event)
        if self._fail is not None:
            raise self._fail
        return {"ok": True}


class NeverEmitsService(FakeAgentService):
    def send_message(
        self,
        project_id: uuid.UUID,
        thread_id: uuid.UUID,
        content: str,
        principal: Principal,
        *,
        event_sink: Callable[[dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        raise AssertionError("send_message must not be called when validation fails")


class ValidationOnlyService(FakeAgentService):
    def prepare_send(
        self,
        project_id: uuid.UUID,
        thread_id: uuid.UUID,
        content: str,
        principal: Principal,
    ) -> None:
        raise AgentValidationFailed("message content must not be empty")


def _parse_sse(body: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    for block in body.split("\n\n"):
        if not block.strip():
            continue
        name = next(line[len("event: ") :] for line in block.split("\n") if line.startswith("event: "))
        data = next(
            json.loads(line[len("data: ") :]) for line in block.split("\n") if line.startswith("data: ")
        )
        events.append((name, data))
        assert data["type"] == name
    return events


def test_stream_emits_scripted_events_in_order(client: TestClient) -> None:
    project_id = uuid.UUID("01a20000-0000-7000-8000-000000000001")
    thread_id = uuid.UUID("01a20000-0000-7000-8000-000000000002")
    events = [
        {"type": "run_started", "runId": "r1", "threadId": str(thread_id)},
        {"type": "step_started", "step": 1},
        {"type": "tool_result", "step": 1, "tool": "query_objects", "status": "succeeded"},
        {"type": "citations", "items": [{"objectType": "Order", "primaryKey": "O-1"}]},
        {"type": "assistant_message", "messageId": "m1", "content": "共 1 个 Order 对象。"},
        {"type": "run_completed", "status": "succeeded", "steps": 2},
    ]
    service = FakeAgentService(events)
    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_agent_service] = lambda: service

    with client.stream(
        "POST",
        f"/api/v1/projects/{project_id}/agent/threads/{thread_id}/messages/stream",
        json={"content": "最近订单有哪些？"},
    ) as response:
        assert response.status_code == 200
        assert response.headers["content-type"].startswith("text/event-stream")
        assert response.headers["cache-control"] == "no-cache"
        body = "".join(chunk for chunk in response.iter_text())

    parsed = _parse_sse(body)
    assert [name for name, _ in parsed] == [
        "run_started",
        "step_started",
        "tool_result",
        "citations",
        "assistant_message",
        "run_completed",
    ]
    assert service.calls["prepare"]["threadId"] == thread_id
    assert service.calls["send"]["hasSink"] is True
    assert service.calls["send"]["content"] == "最近订单有哪些？"


def test_stream_closes_with_error_frame_when_turn_fails(client: TestClient) -> None:
    project_id = uuid.uuid4()
    thread_id = uuid.uuid4()
    from odp_db.agent_service import AgentRunFailed

    failure = AgentRunFailed("agent run failed")
    service = FakeAgentService([{"type": "run_started", "runId": "r1"}], fail=failure)
    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_agent_service] = lambda: service

    response = client.post(
        f"/api/v1/projects/{project_id}/agent/threads/{thread_id}/messages/stream",
        json={"content": "触发失败"},
    )

    assert response.status_code == 200
    parsed = _parse_sse(response.text)
    assert [name for name, _ in parsed][-1] == "error"
    last = parsed[-1][1]
    assert last["errorCode"] == "AGENT_RUN_FAILED"
    assert parsed[-2][0] == "run_started"


def test_stream_validation_error_returns_structured_json(client: TestClient) -> None:
    project_id = uuid.uuid4()
    thread_id = uuid.uuid4()
    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_agent_service] = lambda: ValidationOnlyService(events=[])

    response = client.post(
        f"/api/v1/projects/{project_id}/agent/threads/{thread_id}/messages/stream",
        json={"content": "   " * 0 + "ok"},
    )

    assert response.status_code == 422, response.text
    payload = response.json()
    assert payload["error"]["code"] == "INVALID_AGENT_REQUEST"


def test_stream_endpoint_is_published_in_openapi(client: TestClient) -> None:
    schema = app.openapi()
    path = "/api/v1/projects/{project_id}/agent/threads/{thread_id}/messages/stream"
    assert path in schema["paths"]
    assert "post" in schema["paths"][path]
