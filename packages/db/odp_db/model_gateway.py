"""Project-scoped model gateway (D6-T3).

The gateway is intentionally small: it normalises one chat-completion call over
an OpenAI-compatible HTTP API, plus a deterministic ``mock`` provider used by
tests and the local demo. Provider selection, secrets, budgets, and persistence
live in :mod:`odp_db.agent_service`; this module only knows how to talk to a
model and how to report usage.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from odp_db.ontology_service import OntologyServiceError

_OPENAI_DEFAULT_BASE_URL = "https://api.openai.com/v1"
_RETRY_STATUSES = frozenset({429, 500, 502, 503, 504})
_DEFAULT_OPENAI_SECRET = "OPENAI_API_KEY"
_MAX_ERROR_BODY = 500
_OBJECT_TYPES_RE = re.compile(r"Published object types:\s*([^.\n]+)")
_TOOL_CALL_RE = re.compile(
    r"(?:action|call)\s+([A-Za-z_][A-Za-z0-9_]*)\s+(\{.*\})",
    re.IGNORECASE | re.DOTALL,
)
# Conservative v1 heuristic: only route to semantic search when the user
# explicitly asks for meaning-level/fuzzy retrieval.
_SEMANTIC_HINT_RE = re.compile(r"语义|相似|类似|模糊|相关")


class ModelGatewayError(OntologyServiceError):
    """Base error raised by the model gateway."""

    code = "MODEL_GATEWAY_ERROR"
    status_code = 502


class ModelConfigInvalid(ModelGatewayError):
    code = "INVALID_MODEL_CONFIG"
    status_code = 422


class ModelDisabled(ModelGatewayError):
    code = "MODEL_DISABLED"
    status_code = 409


class ModelSecretMissing(ModelGatewayError):
    code = "MODEL_SECRET_MISSING"
    status_code = 409


class ModelProviderError(ModelGatewayError):
    code = "MODEL_PROVIDER_ERROR"
    status_code = 502


class ModelBudgetExceeded(ModelGatewayError):
    code = "MODEL_BUDGET_EXCEEDED"
    status_code = 409


@dataclass(frozen=True, slots=True)
class ModelSettings:
    """Effective provider configuration for one project."""

    provider: str = "mock"
    model: str = "mock-1"
    base_url: str | None = None
    secret_ref: str | None = None
    timeout_seconds: int = 30
    max_steps: int = 6
    max_output_tokens: int = 1024
    temperature: float = 0.0
    input_cost_per_million: float = 0.0
    output_cost_per_million: float = 0.0
    budget_usd: float | None = None
    budget_window_days: int = 30
    degrade_model: str | None = None
    enabled: bool = True

    def __post_init__(self) -> None:
        if self.provider not in {"mock", "openai"}:
            raise ModelConfigInvalid(
                "provider must be 'mock' or 'openai'",
                details=[{"field": "provider", "value": self.provider}],
            )
        if not self.model.strip():
            raise ModelConfigInvalid("model must not be empty")
        if self.timeout_seconds < 1 or self.timeout_seconds > 120:
            raise ModelConfigInvalid("timeoutSeconds must be between 1 and 120")
        if self.max_steps < 1 or self.max_steps > 12:
            raise ModelConfigInvalid("maxSteps must be between 1 and 12")
        if self.max_output_tokens < 1 or self.max_output_tokens > 8192:
            raise ModelConfigInvalid("maxOutputTokens must be between 1 and 8192")
        if self.temperature < 0 or self.temperature > 2:
            raise ModelConfigInvalid("temperature must be between 0 and 2")
        if self.input_cost_per_million < 0 or self.output_cost_per_million < 0:
            raise ModelConfigInvalid("model costs must not be negative")
        if self.budget_usd is not None and self.budget_usd < 0:
            raise ModelConfigInvalid("budgetUsd must not be negative")
        if self.budget_window_days < 1 or self.budget_window_days > 365:
            raise ModelConfigInvalid("budgetWindowDays must be between 1 and 365")
        if self.degrade_model is not None and not self.degrade_model.strip():
            raise ModelConfigInvalid("degradeModel must not be empty")

    def resolved_secret_ref(self) -> str:
        if self.provider == "openai":
            return (self.secret_ref or "").strip() or _DEFAULT_OPENAI_SECRET
        return (self.secret_ref or "").strip()

    def secret_configured(self) -> bool:
        reference = self.resolved_secret_ref()
        return bool(reference) and bool(os.environ.get(reference, "").strip())

    def resolved_base_url(self) -> str:
        base = (self.base_url or "").strip() or _OPENAI_DEFAULT_BASE_URL
        return base.rstrip("/")


@dataclass(frozen=True, slots=True)
class ModelToolCall:
    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "arguments": dict(self.arguments),
        }


@dataclass(frozen=True, slots=True)
class ModelUsage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "promptTokens": self.prompt_tokens,
            "completionTokens": self.completion_tokens,
            "totalTokens": self.total_tokens,
            "costUsd": round(self.cost_usd, 8),
        }


@dataclass(frozen=True, slots=True)
class ModelResponse:
    content: str | None
    tool_calls: tuple[ModelToolCall, ...]
    usage: ModelUsage
    finish_reason: str | None
    provider: str
    model: str
    latency_ms: int

    @property
    def has_tool_calls(self) -> bool:
        return bool(self.tool_calls)


class ModelProvider(Protocol):
    name: str

    def complete(
        self,
        settings: ModelSettings,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        on_token: Callable[[str], None] | None = None,
    ) -> ModelResponse: ...


class MockModelProvider:
    """Deterministic provider used by tests and the offline demo.

    The mock is deliberately simple and inspectable:

    * it calls ``list_object_types`` when the projected schema is unknown;
    * it queries the first object type named in the user message (or the first
      published type);
    * it supports explicit ``action <tool> <json>`` and ``call <tool> <json>``
      instructions for scripted demos;
    * after a tool result it always produces a deterministic final answer.
    """

    name = "mock"

    def complete(
        self,
        settings: ModelSettings,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        on_token: Callable[[str], None] | None = None,
    ) -> ModelResponse:
        response = self._complete_sync(settings, messages, tools)
        if on_token is not None and response.content:
            for chunk in _token_chunks(response.content):
                on_token(chunk)
        return response

    def _complete_sync(
        self,
        settings: ModelSettings,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
    ) -> ModelResponse:
        started = time.perf_counter()
        final = self._final_message(messages)
        if final is not None:
            answer = self._answer(final)
            usage = _estimate_usage(messages, answer, settings)
            return ModelResponse(
                content=answer,
                tool_calls=(),
                usage=usage,
                finish_reason="stop",
                provider=self.name,
                model=settings.model,
                latency_ms=_elapsed_ms(started),
            )

        user_text = _last_user_text(messages)
        tool_names = {str(tool.get("name")) for tool in tools}
        call = self._choose_call(user_text, messages, tools, tool_names)
        content: str | None = None if call is not None else self._fallback_answer(user_text)
        usage = _estimate_usage(messages, content or "", settings)
        return ModelResponse(
            content=content,
            tool_calls=(call,) if call is not None else (),
            usage=usage,
            finish_reason="tool_calls" if call is not None else "stop",
            provider=self.name,
            model=settings.model,
            latency_ms=_elapsed_ms(started),
        )

    def _choose_call(
        self,
        user_text: str,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        tool_names: set[str],
    ) -> ModelToolCall | None:
        counter = 1 + sum(1 for message in messages if message.get("tool_calls"))
        explicit = _TOOL_CALL_RE.search(user_text)
        if explicit is not None:
            name = explicit.group(1)
            if name in tool_names:
                try:
                    arguments = json.loads(explicit.group(2))
                except json.JSONDecodeError as exc:
                    raise ModelProviderError(
                        "mock instruction contains invalid JSON arguments",
                        details=[{"tool": name, "error": str(exc)}],
                    ) from exc
                if not isinstance(arguments, dict):
                    raise ModelProviderError(
                        "mock instruction arguments must be a JSON object",
                        details=[{"tool": name}],
                    )
                return ModelToolCall(
                    id=f"mock-call-{counter}",
                    name=name,
                    arguments=arguments,
                )

        object_types = _published_object_types(messages)
        if not object_types:
            if "list_object_types" in tool_names:
                return ModelToolCall(
                    id=f"mock-call-{counter}",
                    name="list_object_types",
                    arguments={},
                )
            return None

        if "query_objects" not in tool_names:
            return None
        selected = _select_object_type(user_text, object_types)
        if "semantic_search" in tool_names and _SEMANTIC_HINT_RE.search(user_text):
            return ModelToolCall(
                id=f"mock-call-{counter}",
                name="semantic_search",
                arguments={"objectType": selected, "query": user_text, "limit": 5},
            )
        return ModelToolCall(
            id=f"mock-call-{counter}",
            name="query_objects",
            arguments={"objectType": selected, "limit": 5},
        )

    def _answer(self, tool_message: Mapping[str, Any]) -> str:
        name = str(tool_message.get("name") or "tool")
        raw = tool_message.get("content")
        if not isinstance(raw, str):
            return f"工具 {name} 已返回结果。"
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError:
            return f"工具 {name} 已返回结果。"

        if not isinstance(payload, dict):
            return f"工具 {name} 已返回结果。"

        error = payload.get("error")
        if isinstance(error, dict):
            return (
                f"工具 {name} 调用失败："
                f"{error.get('code', 'ERROR')} {error.get('message', '')}".strip()
            )

        if name == "query_objects":
            object_type = payload.get("objectType", "对象")
            total = payload.get("total", 0)
            items = payload.get("items") or []
            if not items:
                return f"未找到匹配的 {object_type} 对象。"
            samples = "、".join(
                f"{item.get('title', item.get('primaryKey', '?'))}（{item.get('primaryKey', '?')}）"
                for item in items[:3]
                if isinstance(item, dict)
            )
            return f"共 {total} 个 {object_type} 对象。示例：{samples}。"

        if name == "semantic_search":
            total = payload.get("total", 0)
            indexed = payload.get("indexed", 0)
            items = payload.get("items") or []
            if not items:
                if not indexed:
                    return "该对象类型尚未建立语义索引，请先运行重建索引。"
                return "没有找到语义上相关度足够高的对象。"
            matches = []
            for hit in items[:3]:
                if not isinstance(hit, dict):
                    continue
                problem = hit.get("object") or {}
                matches.append(
                    f"{problem.get('title', problem.get('primaryKey', '?'))}"
                    f"（{problem.get('primaryKey', '?')}，相关度 "
                    f"{round(float(hit.get('score') or 0), 2)}）"
                )
            return f"按语义检索到 {total} 个候选中的 {len(matches)} 条：{'、'.join(matches)}。"

        if name == "list_object_types":
            names = [
                str(item.get("apiName"))
                for item in payload.get("objectTypes") or []
                if isinstance(item, dict) and item.get("apiName")
            ]
            return f"已发布对象类型：{'、'.join(names)}。" if names else "当前没有已发布对象类型。"

        if name == "get_object":
            item = payload.get("object")
            if isinstance(item, dict):
                return (
                    f"{item.get('title', item.get('primaryKey'))}"
                    f"（{item.get('primaryKey')}）是 {item.get('objectType')} 对象，"
                    f"版本 {item.get('revision')}。"
                )
            return "对象已返回。"

        if name == "describe_object_type":
            api_name = payload.get("apiName") or "对象类型"
            properties = payload.get("properties") or []
            return f"{api_name} 有 {len(properties)} 个属性。"

        if "execution" in payload:
            action_type = payload.get("actionType", "动作")
            execution = payload.get("execution") or {}
            status = execution.get("status") if isinstance(execution, dict) else None
            execution_id = execution.get("id") if isinstance(execution, dict) else None
            if payload.get("proposal"):
                return (
                    f"已创建 {action_type} 审批提案，执行 ID {execution_id}，"
                    "等待人工审批后才会写回。"
                )
            return f"已执行 {action_type}，状态 {status}，执行 ID {execution_id}。"

        return f"工具 {name} 已返回结果。"

    def _final_message(self, messages: Sequence[Mapping[str, Any]]) -> Mapping[str, Any] | None:
        for message in reversed(messages):
            role = message.get("role")
            if role == "tool":
                return message
            if role in {"assistant", "user"}:
                return None
        return None

    def _fallback_answer(self, user_text: str) -> str:
        if user_text.strip():
            return "当前项目没有可用于回答该问题的已发布工具。"
        return "请提出一个关于本项目对象或动作的问题。"


class OpenAIChatProvider:
    """Minimal OpenAI-compatible chat-completions provider."""

    name = "openai"

    def __init__(
        self,
        *,
        transport: httpx.BaseTransport | None = None,
        retries: int = 2,
        retry_backoff_seconds: float = 0.2,
    ) -> None:
        self._transport = transport
        self._retries = max(0, retries)
        self._retry_backoff_seconds = max(0.0, retry_backoff_seconds)

    def complete(
        self,
        settings: ModelSettings,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        on_token: Callable[[str], None] | None = None,
    ) -> ModelResponse:
        if on_token is not None:
            return self._complete_stream(settings, messages, tools, on_token)
        return self._complete_sync(settings, messages, tools)

    def _complete_sync(
        self,
        settings: ModelSettings,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
    ) -> ModelResponse:
        secret_ref = settings.resolved_secret_ref()
        api_key = os.environ.get(secret_ref, "").strip()
        if not api_key:
            raise ModelSecretMissing(
                "model provider secret is not configured",
                details=[{"secretRef": secret_ref}],
            )

        payload: dict[str, Any] = {
            "model": settings.model,
            "messages": [_openai_message(message) for message in messages],
            "max_tokens": settings.max_output_tokens,
            "temperature": settings.temperature,
        }
        if tools:
            payload["tools"] = [_openai_tool(tool) for tool in tools]
            payload["tool_choice"] = "auto"

        url = f"{settings.resolved_base_url()}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        started = time.perf_counter()
        last_error: ModelProviderError | None = None

        for attempt in range(self._retries + 1):
            try:
                with httpx.Client(
                    timeout=settings.timeout_seconds,
                    transport=self._transport,
                ) as client:
                    response = client.post(url, json=payload, headers=headers)
            except httpx.HTTPError as exc:
                last_error = ModelProviderError(
                    "model provider request failed",
                    details=[{"provider": self.name, "error": str(exc)}],
                )
                if attempt < self._retries:
                    time.sleep(self._retry_backoff_seconds * (2**attempt))
                    continue
                raise last_error from exc

            if response.status_code in _RETRY_STATUSES and attempt < self._retries:
                time.sleep(self._retry_backoff_seconds * (2**attempt))
                continue
            if response.status_code >= 400:
                raise ModelProviderError(
                    "model provider returned an error",
                    details=[
                        {
                            "provider": self.name,
                            "status": response.status_code,
                            "body": response.text[:_MAX_ERROR_BODY],
                        }
                    ],
                )
            break
        else:  # pragma: no cover - defensive; the loop always breaks or raises
            raise last_error or ModelProviderError("model provider request failed")

        data = response.json()
        try:
            choice = data["choices"][0]
            message = choice.get("message") or {}
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelProviderError(
                "model provider response has no choices",
                details=[{"provider": self.name}],
            ) from exc

        tool_calls = tuple(
            _parse_openai_tool_call(item) for item in (message.get("tool_calls") or [])
        )
        usage_payload = data.get("usage") or {}
        prompt_tokens = _coerce_int(usage_payload.get("prompt_tokens"))
        completion_tokens = _coerce_int(usage_payload.get("completion_tokens"))
        total_tokens = _coerce_int(usage_payload.get("total_tokens"))
        if total_tokens == 0:
            total_tokens = prompt_tokens + completion_tokens
        cost = (
            prompt_tokens * settings.input_cost_per_million
            + completion_tokens * settings.output_cost_per_million
        ) / 1_000_000

        content = message.get("content")
        return ModelResponse(
            content=content if isinstance(content, str) else None,
            tool_calls=tool_calls,
            usage=ModelUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cost_usd=round(cost, 8),
            ),
            finish_reason=str(choice.get("finish_reason") or ""),
            provider=self.name,
            model=settings.model,
            latency_ms=_elapsed_ms(started),
        )


    def _complete_stream(
        self,
        settings: ModelSettings,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        on_token: Callable[[str], None],
    ) -> ModelResponse:
        """Stream text deltas while accumulating a normal ModelResponse."""

        secret_ref = settings.resolved_secret_ref()
        api_key = os.environ.get(secret_ref, "").strip()
        if not api_key:
            raise ModelSecretMissing(
                "model provider secret is not configured",
                details=[{"secretRef": secret_ref}],
            )
        payload: dict[str, Any] = {
            "model": settings.model,
            "messages": [_openai_message(message) for message in messages],
            "max_tokens": settings.max_output_tokens,
            "temperature": settings.temperature,
            "stream": True,
            "stream_options": {"include_usage": True},
        }
        if tools:
            payload["tools"] = [_openai_tool(tool) for tool in tools]
            payload["tool_choice"] = "auto"
        url = f"{settings.resolved_base_url()}/chat/completions"
        headers = {
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        }
        started = time.perf_counter()
        last_error: ModelProviderError | None = None

        for attempt in range(self._retries + 1):
            try:
                with httpx.Client(
                    timeout=settings.timeout_seconds, transport=self._transport
                ) as client, client.stream("POST", url, json=payload, headers=headers) as response:
                    if response.status_code in _RETRY_STATUSES and attempt < self._retries:
                        time.sleep(self._retry_backoff_seconds * (2**attempt))
                        continue
                    if response.status_code >= 400:
                        body = response.read().decode("utf-8", errors="replace")
                        raise ModelProviderError(
                            "model provider returned an error",
                            details=[
                                {
                                    "provider": self.name,
                                    "status": response.status_code,
                                    "body": body[:_MAX_ERROR_BODY],
                                }
                            ],
                        )
                    content_parts: list[str] = []
                    tool_parts: dict[int, dict[str, str]] = {}
                    finish_reason = ""
                    usage_payload: dict[str, Any] = {}
                    for line in response.iter_lines():
                        text = line.strip()
                        if not text.startswith("data:"):
                            continue
                        data = text[5:].strip()
                        if data == "[DONE]":
                            break
                        try:
                            chunk = json.loads(data)
                        except json.JSONDecodeError:
                            continue
                        for choice in chunk.get("choices") or []:
                            delta = choice.get("delta") or {}
                            token = delta.get("content")
                            if isinstance(token, str) and token:
                                content_parts.append(token)
                                on_token(token)
                            for item in delta.get("tool_calls") or []:
                                index = int(item.get("index") or 0)
                                entry = tool_parts.setdefault(
                                    index, {"id": "", "name": "", "arguments": ""}
                                )
                                if item.get("id"):
                                    entry["id"] = str(item["id"])
                                function = item.get("function") or {}
                                if function.get("name"):
                                    entry["name"] = str(function["name"])
                                if function.get("arguments"):
                                    entry["arguments"] += str(function["arguments"])
                            if choice.get("finish_reason"):
                                finish_reason = str(choice["finish_reason"])
                        chunk_usage = chunk.get("usage")
                        if isinstance(chunk_usage, dict):
                            usage_payload = chunk_usage
                    break
            except httpx.HTTPError as exc:
                last_error = ModelProviderError(
                    "model provider request failed",
                    details=[{"provider": self.name, "error": str(exc)}],
                )
                if attempt < self._retries:
                    time.sleep(self._retry_backoff_seconds * (2**attempt))
                    continue
                raise last_error from exc

        prompt_tokens = _coerce_int(usage_payload.get("prompt_tokens"))
        completion_tokens = _coerce_int(usage_payload.get("completion_tokens"))
        total_tokens = _coerce_int(usage_payload.get("total_tokens")) or (
            prompt_tokens + completion_tokens
        )
        cost = (
            prompt_tokens * settings.input_cost_per_million
            + completion_tokens * settings.output_cost_per_million
        ) / 1_000_000

        parsed_calls: list[ModelToolCall] = []
        for index in sorted(tool_parts):
            entry = tool_parts[index]
            try:
                arguments = json.loads(entry["arguments"]) if entry["arguments"] else {}
            except json.JSONDecodeError:
                arguments = {}
            parsed_calls.append(
                ModelToolCall(
                    id=entry["id"] or f"call_{index}",
                    name=entry["name"],
                    arguments=arguments if isinstance(arguments, dict) else {},
                )
            )
        content = "".join(content_parts) or None
        return ModelResponse(
            content=content,
            tool_calls=tuple(parsed_calls),
            usage=ModelUsage(
                prompt_tokens=prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
                cost_usd=round(cost, 8),
            ),
            finish_reason=finish_reason or None,
            provider=self.name,
            model=settings.model,
            latency_ms=_elapsed_ms(started),
        )


class ModelGateway:
    """Dispatch one completion request to the configured provider."""

    def __init__(
        self,
        *,
        openai_transport: httpx.BaseTransport | None = None,
        retries: int = 2,
        retry_backoff_seconds: float = 0.2,
    ) -> None:
        self._providers: dict[str, ModelProvider] = {
            "mock": MockModelProvider(),
            "openai": OpenAIChatProvider(
                transport=openai_transport,
                retries=retries,
                retry_backoff_seconds=retry_backoff_seconds,
            ),
        }

    def complete(
        self,
        settings: ModelSettings,
        messages: Sequence[Mapping[str, Any]],
        tools: Sequence[Mapping[str, Any]],
        on_token: Callable[[str], None] | None = None,
    ) -> ModelResponse:
        if not settings.enabled:
            raise ModelDisabled("project model configuration is disabled")
        provider = self._providers.get(settings.provider)
        if provider is None:
            raise ModelConfigInvalid(
                "unsupported model provider",
                details=[{"provider": settings.provider}],
            )
        return provider.complete(settings, messages, tools, on_token=on_token)


# ----------------------------------------------------------------------
# Helpers
# ----------------------------------------------------------------------


def _token_chunks(text: str, size: int = 6) -> Iterator[str]:
    """Deterministic mock token deltas used by the offline streaming demo."""

    for position in range(0, len(text), size):
        yield text[position : position + size]


def _elapsed_ms(started: float) -> int:
    return max(0, int((time.perf_counter() - started) * 1000))


def _estimate_usage(
    messages: Sequence[Mapping[str, Any]],
    completion: str,
    settings: ModelSettings,
) -> ModelUsage:
    prompt_chars = sum(
        len(str(message.get("content") or ""))
        + len(json.dumps(message.get("tool_calls") or [], ensure_ascii=False))
        for message in messages
    )
    prompt_tokens = max(1, prompt_chars // 4)
    completion_tokens = max(1, len(completion) // 4)
    cost = (
        prompt_tokens * settings.input_cost_per_million
        + completion_tokens * settings.output_cost_per_million
    ) / 1_000_000
    return ModelUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        cost_usd=round(cost, 8),
    )


def _last_user_text(messages: Sequence[Mapping[str, Any]]) -> str:
    for message in reversed(messages):
        if message.get("role") == "user":
            content = message.get("content")
            return content if isinstance(content, str) else ""
    return ""


def _published_object_types(messages: Sequence[Mapping[str, Any]]) -> list[str]:
    for message in messages:
        if message.get("role") != "system":
            continue
        content = message.get("content")
        if not isinstance(content, str):
            continue
        match = _OBJECT_TYPES_RE.search(content)
        if match is None:
            continue
        names = [item.strip() for item in match.group(1).split(",")]
        return [name for name in names if name and name != "none"]
    return []


def _select_object_type(user_text: str, object_types: Sequence[str]) -> str:
    lowered = user_text.lower()
    for name in object_types:
        if name.lower() in lowered:
            return name
    return object_types[0]


def _openai_message(message: Mapping[str, Any]) -> dict[str, Any]:
    role = str(message.get("role") or "user")
    payload: dict[str, Any] = {"role": role}
    content = message.get("content")
    payload["content"] = content if isinstance(content, str) else None
    if role == "tool":
        payload["tool_call_id"] = str(message.get("tool_call_id") or "")
        name = message.get("name")
        if name:
            payload["name"] = str(name)
    tool_calls = message.get("tool_calls")
    if role == "assistant" and tool_calls:
        payload["tool_calls"] = [
            {
                "id": str(item.get("id") or ""),
                "type": "function",
                "function": {
                    "name": str(item.get("name") or ""),
                    "arguments": json.dumps(item.get("arguments") or {}, ensure_ascii=False),
                },
            }
            for item in tool_calls
            if isinstance(item, dict)
        ]
    return payload


def _openai_tool(tool: Mapping[str, Any]) -> dict[str, Any]:
    function: dict[str, Any] = {
        "name": str(tool.get("name") or ""),
        "description": str(tool.get("description") or ""),
        "parameters": tool.get("inputSchema")
        or {"type": "object", "properties": {}, "additionalProperties": False},
    }
    return {"type": "function", "function": function}


def _parse_openai_tool_call(item: Any) -> ModelToolCall:
    if not isinstance(item, dict):
        raise ModelProviderError("model provider returned an invalid tool call")
    function = item.get("function")
    if not isinstance(function, dict):
        raise ModelProviderError("model provider returned an invalid tool call")
    name = str(function.get("name") or "")
    if not name:
        raise ModelProviderError("model provider returned a tool call without a name")
    raw_arguments = function.get("arguments") or "{}"
    if isinstance(raw_arguments, dict):
        arguments = raw_arguments
    else:
        try:
            arguments = json.loads(str(raw_arguments))
        except json.JSONDecodeError as exc:
            raise ModelProviderError(
                "model provider returned invalid tool arguments",
                details=[{"tool": name, "error": str(exc)}],
            ) from exc
    if not isinstance(arguments, dict):
        raise ModelProviderError(
            "model provider tool arguments must be an object",
            details=[{"tool": name}],
        )
    return ModelToolCall(
        id=str(item.get("id") or f"call-{name}"),
        name=name,
        arguments=arguments,
    )


def _coerce_int(value: Any) -> int:
    try:
        return max(0, int(value))
    except (TypeError, ValueError):
        return 0
