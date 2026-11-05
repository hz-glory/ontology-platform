"""Unit tests for the deterministic mock and OpenAI-compatible providers."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from odp_db.model_gateway import (
    MockModelProvider,
    ModelConfigInvalid,
    ModelDisabled,
    ModelGateway,
    ModelProviderError,
    ModelSecretMissing,
    ModelSettings,
)

_TOOLS: list[dict[str, Any]] = [
    {
        "name": "query_objects",
        "title": "Query objects",
        "description": "Query objects",
        "inputSchema": {
            "type": "object",
            "properties": {"objectType": {"type": "string"}},
            "required": ["objectType"],
            "additionalProperties": False,
        },
    },
    {
        "name": "list_object_types",
        "title": "List object types",
        "description": "List object types",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "approve_refund",
        "title": "Approve refund",
        "description": "Approve refund",
        "inputSchema": {
            "type": "object",
            "properties": {
                "refund": {"type": "string"},
                "approvedAmount": {"type": "string"},
                "reason": {"type": "string"},
                "idempotencyKey": {"type": "string"},
            },
            "required": ["refund", "approvedAmount", "reason", "idempotencyKey"],
            "additionalProperties": False,
        },
    },
]


def _messages(user: str) -> list[dict[str, Any]]:
    return [
        {
            "role": "system",
            "content": (
                "You are the ODP agent.\n"
                "Published object types: Order, Supplier, Product.\n"
                "Available tools: query_objects, list_object_types."
            ),
        },
        {"role": "user", "content": user},
    ]


def _mock_settings() -> ModelSettings:
    return ModelSettings(provider="mock", model="mock-1")


def test_mock_queries_object_type_named_by_user() -> None:
    response = MockModelProvider().complete(
        _mock_settings(),
        _messages("Show me supplier records"),
        _TOOLS,
    )

    assert response.has_tool_calls
    call = response.tool_calls[0]
    assert call.name == "query_objects"
    assert call.arguments == {"objectType": "Supplier", "limit": 5}
    assert response.content is None
    assert response.finish_reason == "tool_calls"
    assert response.usage.total_tokens > 0


def test_mock_defaults_to_first_object_type() -> None:
    response = MockModelProvider().complete(
        _mock_settings(),
        _messages("What does the data look like?"),
        _TOOLS,
    )

    assert response.tool_calls[0].arguments["objectType"] == "Order"


def test_mock_answers_from_tool_result() -> None:
    messages = _messages("Show orders")
    messages.append(
        {
            "role": "tool",
            "tool_call_id": "mock-call-1",
            "name": "query_objects",
            "content": json.dumps(
                {
                    "objectType": "Order",
                    "total": 2,
                    "items": [
                        {"objectType": "Order", "primaryKey": "O-1", "title": "Order 1"},
                        {"objectType": "Order", "primaryKey": "O-2", "title": "Order 2"},
                    ],
                }
            ),
        }
    )

    response = MockModelProvider().complete(_mock_settings(), messages, _TOOLS)

    assert response.content is not None
    assert "共 2 个 Order 对象" in response.content
    assert "O-1" in response.content
    assert not response.has_tool_calls
    assert response.finish_reason == "stop"


def test_mock_lists_object_types_when_schema_is_unknown() -> None:
    messages = [
        {"role": "system", "content": "You are the ODP agent."},
        {"role": "user", "content": "What object types exist?"},
    ]

    response = MockModelProvider().complete(_mock_settings(), messages, _TOOLS)

    assert response.tool_calls[0].name == "list_object_types"


def test_mock_supports_explicit_action_instruction() -> None:
    messages = _messages(
        'action approve_refund {"refund": "RF-1", "approvedAmount": "50.00", "reason": "ok"}'
    )

    response = MockModelProvider().complete(_mock_settings(), messages, _TOOLS)

    call = response.tool_calls[0]
    assert call.name == "approve_refund"
    assert call.arguments["refund"] == "RF-1"


def test_mock_rejects_invalid_instruction_json() -> None:
    messages = _messages("action approve_refund {not-json}")

    with pytest.raises(ModelProviderError):
        MockModelProvider().complete(_mock_settings(), messages, _TOOLS)


def test_openai_provider_parses_tool_call_and_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_OPENAI_KEY", "secret")

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://example.test/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer secret"
        body = json.loads(request.content)
        assert body["model"] == "gpt-test"
        assert body["tools"][0]["function"]["name"] == "query_objects"
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": None,
                            "tool_calls": [
                                {
                                    "id": "call-1",
                                    "type": "function",
                                    "function": {
                                        "name": "query_objects",
                                        "arguments": '{"objectType": "Order"}',
                                    },
                                }
                            ],
                        },
                        "finish_reason": "tool_calls",
                    }
                ],
                "usage": {
                    "prompt_tokens": 100,
                    "completion_tokens": 20,
                    "total_tokens": 120,
                },
            },
        )

    gateway = ModelGateway(
        openai_transport=httpx.MockTransport(handler),
        retries=0,
    )
    settings = ModelSettings(
        provider="openai",
        model="gpt-test",
        base_url="https://example.test/v1",
        secret_ref="TEST_OPENAI_KEY",
        input_cost_per_million=1.0,
        output_cost_per_million=2.0,
    )

    response = gateway.complete(settings, _messages("Show orders"), _TOOLS)

    assert response.tool_calls[0].name == "query_objects"
    assert response.tool_calls[0].arguments == {"objectType": "Order"}
    assert response.usage.prompt_tokens == 100
    assert response.usage.completion_tokens == 20
    assert response.usage.total_tokens == 120
    assert response.usage.cost_usd == pytest.approx(0.00014)


def test_openai_provider_requires_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("MISSING_KEY", raising=False)
    gateway = ModelGateway(retries=0)
    settings = ModelSettings(
        provider="openai",
        model="gpt-test",
        secret_ref="MISSING_KEY",
    )

    with pytest.raises(ModelSecretMissing):
        gateway.complete(settings, _messages("hello"), _TOOLS)


def test_openai_provider_retries_server_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_OPENAI_KEY", "secret")
    attempts: list[int] = []

    def handler(request: httpx.Request) -> httpx.Response:
        attempts.append(1)
        if len(attempts) == 1:
            return httpx.Response(500, text="boom")
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {"content": "done"},
                        "finish_reason": "stop",
                    }
                ],
                "usage": {"prompt_tokens": 3, "completion_tokens": 1},
            },
        )

    gateway = ModelGateway(
        openai_transport=httpx.MockTransport(handler),
        retries=1,
        retry_backoff_seconds=0.0,
    )
    settings = ModelSettings(
        provider="openai",
        model="gpt-test",
        secret_ref="TEST_OPENAI_KEY",
    )

    response = gateway.complete(settings, _messages("hello"), _TOOLS)

    assert response.content == "done"
    assert len(attempts) == 2


def test_openai_provider_reports_persistent_errors(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("TEST_OPENAI_KEY", "secret")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, text="unavailable")

    gateway = ModelGateway(
        openai_transport=httpx.MockTransport(handler),
        retries=0,
    )
    settings = ModelSettings(
        provider="openai",
        model="gpt-test",
        secret_ref="TEST_OPENAI_KEY",
    )

    with pytest.raises(ModelProviderError) as exc:
        gateway.complete(settings, _messages("hello"), _TOOLS)

    assert exc.value.details[0]["status"] == 503


def test_gateway_rejects_disabled_config() -> None:
    with pytest.raises(ModelDisabled):
        ModelGateway().complete(
            ModelSettings(enabled=False),
            _messages("hello"),
            _TOOLS,
        )


def test_model_settings_validate_ranges() -> None:
    with pytest.raises(ModelConfigInvalid):
        ModelSettings(provider="unknown")
    with pytest.raises(ModelConfigInvalid):
        ModelSettings(max_steps=0)
    with pytest.raises(ModelConfigInvalid):
        ModelSettings(temperature=3)
