"""API wiring tests for model configuration and agent endpoints."""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from odp_api.dependencies import get_agent_service, get_principal
from odp_api.main import app
from odp_core.auth import Principal
from odp_core.enums import ActorType, Role
from odp_db.agent_service import (
    AgentMessageView,
    AgentRunView,
    AgentThreadDetail,
    AgentThreadView,
    AgentTurnResult,
    ModelConfigPatch,
    ModelConfigView,
    ModelUsageItemView,
    ModelUsageView,
)


@pytest.fixture()
def client() -> Iterator[TestClient]:
    app.dependency_overrides.clear()
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def _principal() -> Principal:
    return Principal(
        subject="agent-api-test",
        actor_type=ActorType.DEVELOPMENT,
        roles=frozenset({Role.OWNER}),
        tenant_id=uuid.uuid4(),
    )


def _now() -> datetime:
    return datetime(2026, 11, 5, 12, 0, tzinfo=UTC)


def _thread(project_id: uuid.UUID) -> AgentThreadView:
    return AgentThreadView(
        id=uuid.uuid4(),
        project_id=project_id,
        title="Order review",
        created_by="tester",
        created_at=_now(),
        updated_at=_now(),
    )


def _message(role: str, content: str | None) -> AgentMessageView:
    return AgentMessageView(
        id=uuid.uuid4(),
        role=role,
        content=content,
        tool_calls=[],
        citations=[],
        usage={},
        created_at=_now(),
    )


def _run(thread_id: uuid.UUID) -> AgentRunView:
    return AgentRunView(
        id=uuid.uuid4(),
        thread_id=thread_id,
        status="succeeded",
        provider="mock",
        model="mock-1",
        steps=2,
        tool_calls=[{"step": 1, "tool": "query_objects", "status": "succeeded"}],
        citations=[
            {
                "objectType": "Order",
                "primaryKey": "O-1",
                "objectId": str(uuid.uuid4()),
                "title": "ORD-1001",
            }
        ],
        proposals=[],
        usage={"promptTokens": 10, "completionTokens": 5, "totalTokens": 15},
        error=None,
        created_at=_now(),
        finished_at=_now(),
    )


def _config(project_id: uuid.UUID) -> ModelConfigView:
    return ModelConfigView(
        id=None,
        project_id=project_id,
        provider="mock",
        model="mock-1",
        base_url=None,
        secret_ref=None,
        timeout_seconds=30,
        max_steps=6,
        max_output_tokens=1024,
        temperature=0.0,
        input_cost_per_million=0.0,
        output_cost_per_million=0.0,
        budget_usd=None,
        budget_window_days=30,
        degrade_model=None,
        enabled=True,
        revision=0,
        configured=False,
        secret_configured=False,
        updated_by=None,
        created_at=None,
        updated_at=None,
    )


class FakeAgentService:
    def __init__(self, project_id: uuid.UUID) -> None:
        self.project_id = project_id
        self.thread = _thread(project_id)
        self.run = _run(self.thread.id)
        self.user_message = _message("user", "请查询 Order 对象")
        self.assistant_message = _message("assistant", "共 1 个 Order 对象。")
        self.calls: dict[str, Any] = {}

    def get_model_config(self, project_id: uuid.UUID, principal: Principal) -> ModelConfigView:
        self.calls["get_model_config"] = (project_id, principal)
        return _config(project_id)

    def update_model_config(
        self,
        project_id: uuid.UUID,
        patch: ModelConfigPatch,
        principal: Principal,
        *,
        expected_revision: int | None = None,
    ) -> ModelConfigView:
        self.calls["update_model_config"] = (project_id, patch, principal, expected_revision)
        view = _config(project_id)
        return replace(
            view,
            provider=patch.provider or view.provider,
            model=patch.model or view.model,
            budget_usd=patch.budget_usd if patch.budget_usd is not None else view.budget_usd,
            budget_window_days=(
                patch.budget_window_days
                if patch.budget_window_days is not None
                else view.budget_window_days
            ),
            degrade_model=patch.degrade_model or view.degrade_model,
            revision=1,
            configured=True,
        )

    def model_usage(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        days: int = 30,
    ) -> ModelUsageView:
        self.calls["model_usage"] = (project_id, principal, days)
        return ModelUsageView(
            days=days,
            totals={
                "calls": 1,
                "succeeded": 1,
                "failed": 0,
                "promptTokens": 100,
                "completionTokens": 50,
                "totalTokens": 150,
                "costUsd": 0.0015,
            },
            models=(
                ModelUsageItemView(
                    provider="mock",
                    model="mock-model",
                    calls=1,
                    succeeded=1,
                    failed=0,
                    prompt_tokens=100,
                    completion_tokens=50,
                    total_tokens=150,
                    cost_usd=0.0015,
                    avg_latency_ms=120,
                ),
            ),
        )

    def list_threads(
        self,
        project_id: uuid.UUID,
        principal: Principal,
        *,
        limit: int = 50,
        include_archived: bool = False,
    ) -> tuple[AgentThreadView, ...]:
        return (self.thread,)

    def create_thread(
        self, project_id: uuid.UUID, title: str | None, principal: Principal
    ) -> AgentThreadView:
        self.calls["create_thread"] = (project_id, title, principal)
        return self.thread

    def get_thread(
        self, project_id: uuid.UUID, thread_id: uuid.UUID, principal: Principal
    ) -> AgentThreadDetail:
        return AgentThreadDetail(
            thread=self.thread,
            messages=(self.user_message, self.assistant_message),
        )

    def send_message(
        self,
        project_id: uuid.UUID,
        thread_id: uuid.UUID,
        content: str,
        principal: Principal,
    ) -> AgentTurnResult:
        self.calls["send_message"] = (project_id, thread_id, content, principal)
        return AgentTurnResult(
            thread=self.thread,
            run=self.run,
            user_message=self.user_message,
            assistant_message=self.assistant_message,
            citations=tuple(self.run.citations),
            proposals=(),
        )

    def get_run(
        self, project_id: uuid.UUID, run_id: uuid.UUID, principal: Principal
    ) -> AgentRunView:
        return self.run


def _override(client: TestClient, service: FakeAgentService) -> None:
    app.dependency_overrides[get_principal] = _principal
    app.dependency_overrides[get_agent_service] = lambda: service


def test_model_config_get_and_update(client: TestClient) -> None:
    project_id = uuid.uuid4()
    service = FakeAgentService(project_id)
    _override(client, service)

    response = client.get(f"/api/v1/projects/{project_id}/model-config")
    assert response.status_code == 200
    assert response.headers["etag"] == '"0"'
    assert response.json()["provider"] == "mock"
    assert response.json()["maxSteps"] == 6
    assert response.json()["secretConfigured"] is False

    response = client.put(
        f"/api/v1/projects/{project_id}/model-config",
        headers={"If-Match": '"0"'},
        json={"provider": "openai", "model": "gpt-test", "maxSteps": 4,
              "budgetUsd": 1.5, "budgetWindowDays": 7, "degradeModel": "mock-lite"},
    )
    assert response.status_code == 200
    assert response.headers["etag"] == '"1"'
    payload = response.json()
    assert payload["provider"] == "openai"
    assert payload["model"] == "gpt-test"
    assert payload["configured"] is True
    assert payload["budgetUsd"] == 1.5
    assert payload["budgetWindowDays"] == 7
    assert payload["degradeModel"] == "mock-lite"
    project, patch, _principal_value, revision = service.calls["update_model_config"]
    assert project == project_id
    assert patch.provider == "openai"
    assert patch.max_steps == 4
    assert revision == 0


def test_model_usage_endpoint(client: TestClient) -> None:
    project_id = uuid.uuid4()
    service = FakeAgentService(project_id)
    _override(client, service)

    response = client.get(f"/api/v1/projects/{project_id}/model-usage?days=7")
    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["days"] == 7
    assert payload["totals"]["totalTokens"] == 150
    assert payload["models"][0]["provider"] == "mock"
    assert service.calls["model_usage"][2] == 7


def test_agent_thread_lifecycle(client: TestClient) -> None:
    project_id = uuid.uuid4()
    service = FakeAgentService(project_id)
    _override(client, service)

    response = client.post(
        f"/api/v1/projects/{project_id}/agent/threads",
        json={"title": "Order review"},
    )
    assert response.status_code == 200
    assert response.json()["title"] == "Order review"

    response = client.get(f"/api/v1/projects/{project_id}/agent/threads")
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1

    response = client.get(f"/api/v1/projects/{project_id}/agent/threads/{service.thread.id}")
    assert response.status_code == 200
    assert [item["role"] for item in response.json()["messages"]] == ["user", "assistant"]

    response = client.post(
        f"/api/v1/projects/{project_id}/agent/threads/{service.thread.id}/messages",
        json={"content": "请查询 Order 对象"},
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["run"]["citations"][0]["primaryKey"] == "O-1"
    assert payload["assistantMessage"]["content"] == "共 1 个 Order 对象。"
    assert service.calls["send_message"][2] == "请查询 Order 对象"

    response = client.get(f"/api/v1/projects/{project_id}/agent/runs/{service.run.id}")
    assert response.status_code == 200
    assert response.json()["usage"]["totalTokens"] == 15


def test_agent_routes_are_in_openapi(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()
    paths = schema["paths"]
    assert "/api/v1/projects/{project_id}/model-config" in paths
    assert "/api/v1/projects/{project_id}/agent/threads" in paths
    assert "/api/v1/projects/{project_id}/agent/threads/{thread_id}/messages" in paths
    assert "/api/v1/projects/{project_id}/agent/runs/{run_id}" in paths
