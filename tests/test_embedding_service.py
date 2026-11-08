"""Unit tests for the semantic embedding service (no database)."""

from __future__ import annotations

import pytest

from odp_db.embedding_service import (
    DEFAULT_MOCK_DIMENSIONS,
    EmbeddingInvalidConfig,
    EmbeddingSettings,
    MockHashEmbedding,
    _source_text,
    _tokenize,
    embedding_settings_from_env,
    hash_embed,
    vector_to_literal,
)


def _cosine(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=False))


class TestHashEmbedding:
    def test_identical_text_yields_similarity_one(self) -> None:
        vectors = hash_embed(["表面划伤的缺陷记录", "表面划伤的缺陷记录"], 384)
        assert len(vectors) == 2
        assert _cosine(vectors[0], vectors[1]) == pytest.approx(1.0)

    def test_vectors_are_unit_norm(self) -> None:
        vectors = hash_embed(["尺寸超差", "hello world", "焊缝气孔"], 96)
        for vector in vectors:
            assert len(vector) == 96
            assert sum(value * value for value in vector) == pytest.approx(1.0)

    def test_ascii_and_cjk_tokens_are_tokenized(self) -> None:
        tokens = [token for token, _ in _tokenize("PO-0001 表面划伤")]
        assert "po" in tokens
        assert "0001" in tokens
        assert "表面" in tokens
        assert "面划" in tokens

    def test_disjoint_texts_score_near_zero(self) -> None:
        left = hash_embed(["完全不相干的内容词"], 384)[0]
        right = hash_embed(["unrelated words only"], 384)[0]
        assert _cosine(left, right) < 0.1

    def test_empty_text_gives_zero_vector(self) -> None:
        assert hash_embed([""], 64)[0] == [0.0] * 64

    def test_mock_provider_matches_hash_embed(self) -> None:
        provider = MockHashEmbedding(128)
        assert provider.name == "mock"
        assert provider.model == "hash-384"
        assert provider.dimensions == 128
        assert provider.embed(["表面划伤"]) == hash_embed(["表面划伤"], 128)


class TestSettingsFromEnv:
    def test_defaults_to_mock_384(self) -> None:
        settings = embedding_settings_from_env({})
        assert settings == EmbeddingSettings(
            provider="mock",
            model="hash-384",
            dimensions=DEFAULT_MOCK_DIMENSIONS,
        )

    def test_mock_dimensions_override(self) -> None:
        settings = embedding_settings_from_env({"ODP_EMBEDDING_DIMENSIONS": "64"})
        assert settings.dimensions == 64

    def test_mock_dimensions_out_of_range(self) -> None:
        with pytest.raises(EmbeddingInvalidConfig, match="between 16 and 4096"):
            embedding_settings_from_env({"ODP_EMBEDDING_DIMENSIONS": "8"})

    def test_unknown_provider_rejected(self) -> None:
        with pytest.raises(EmbeddingInvalidConfig, match="mock"):
            embedding_settings_from_env({"ODP_EMBEDDING_PROVIDER": "vertex"})

    def test_openai_provider_resolves(self) -> None:
        settings = embedding_settings_from_env(
            {
                "ODP_EMBEDDING_PROVIDER": "openai",
                "ODP_EMBEDDING_MODEL": "text-embedding-3-large",
                "ODP_EMBEDDING_BASE_URL": "https://gateway.example/v1",
                "ODP_EMBEDDING_SECRET_REF": "EMB_KEY",
            }
        )
        assert settings.provider == "openai"
        assert settings.model == "text-embedding-3-large"
        assert settings.base_url == "https://gateway.example/v1"
        assert settings.secret_ref == "EMB_KEY"


class TestVectorLiteral:
    def test_rendering(self) -> None:
        assert vector_to_literal([1.0, 0.5, -0.25]) == "[1,0.5,-0.25]"

    def test_long_vector_rounds_compactly(self) -> None:
        vector = [1 / 3] * 4
        rendered = vector_to_literal(vector)
        assert rendered.startswith("[0.33333333,")
        assert rendered.endswith("]")


class TestSourceText:
    def test_includes_label_key_title_and_text_properties(self) -> None:
        text = _source_text(
            "缺陷",
            "DEF-1",
            "DEF-1 划伤",
            {"description": "表面划伤", "quantity": 3, "notes": "需要处理"},
            ["description", "notes"],
        )
        assert "缺陷" in text
        assert "DEF-1" in text
        assert "表面划伤" in text
        assert "需要处理" in text
        assert "3" not in text  # numeric values ignored
