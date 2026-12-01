"""Token-level streaming from the model gateway through the agent sink."""

from __future__ import annotations

from odp_db.agent_service import _emit
from odp_db.model_gateway import (
    MockModelProvider,
    ModelSettings,
    _token_chunks,
)


def test_token_chunks_cover_text_without_loss() -> None:
    text = "这是一段用于流式输出的中文与 English mixed text."
    chunks = list(_token_chunks(text, size=5))
    assert "".join(chunks) == text
    assert all(chunk for chunk in chunks)


def test_mock_provider_emits_tokens_and_returns_same_response() -> None:
    provider = MockModelProvider()
    settings = ModelSettings()
    messages = [{"role": "tool", "content": "工具结果：找到 3 个对象。"}]
    plain = provider.complete(settings, messages, [])
    deltas: list[str] = []
    streamed = provider.complete(settings, messages, [], on_token=deltas.append)

    assert streamed.content == plain.content
    assert "".join(deltas) == plain.content
    assert len(deltas) > 1


def test_emit_ignores_none_sink() -> None:
    _emit(None, {"type": "token", "delta": "a"})
