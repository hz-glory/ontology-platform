"""Semantic object embeddings (RAG) with deterministic local + OpenAI providers.

The service indexes published object instances into ``object_embeddings``
(pgvector) and answers semantic queries with cosine distance. Authorization
uses the same project/member/published-ontology boundary as object lists, so
semantic results never escape the tenant/project scope.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import time
import uuid
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx
from sqlalchemy import delete, func, select, text
from sqlalchemy.orm import Session

from odp_core.auth import Principal, require_role
from odp_core.enums import (
    BUILDER_ROLES,
    MEMBER_ROLES,
    OntologyVersionStatus,
    ProjectStatus,
)
from odp_core.ontology import (
    CELL_CLASSIFICATION_KEY,
    CELL_MARKINGS_KEY,
    object_allowed,
)
from odp_db.models import (
    ObjectEmbedding,
    ObjectRecord,
    ObjectTypeIndex,
    OntologyVersion,
    Project,
)
from odp_db.object_service import (
    _TEXT_TYPE_NAMES,
    ObjectView,
    OntologyNotPublished,
    ProjectNotFound,
    apply_cell_markings,
    apply_markings,
    apply_view_derived,
    property_map,
    resolve_data_type,
    shared_types_for,
)
from odp_db.ontology_service import OntologyServiceError


class EmbeddingServiceError(OntologyServiceError):
    """Base error raised by the semantic embedding service."""

    code = "EMBEDDING_ERROR"
    status_code = 400


class EmbeddingInvalidConfig(EmbeddingServiceError):
    code = "INVALID_EMBEDDING_CONFIG"
    status_code = 422


class EmbeddingSecretMissing(EmbeddingServiceError):
    code = "EMBEDDING_SECRET_MISSING"
    status_code = 409


class EmbeddingProviderError(EmbeddingServiceError):
    code = "EMBEDDING_PROVIDER_ERROR"
    status_code = 502


class EmbeddingDimensionMismatch(EmbeddingServiceError):
    code = "EMBEDDING_DIMENSION_MISMATCH"
    status_code = 409

    def __init__(
        self,
        *,
        expected_dimensions: int,
        stored_dimensions: int,
        object_type: str,
    ) -> None:
        super().__init__(
            "indexed embeddings use a different vector dimension; reindex first",
            details=[
                {"objectType": object_type},
                {"queryDimensions": expected_dimensions},
                {"indexedDimensions": stored_dimensions},
            ],
        )


class SemanticInvalidQuery(EmbeddingServiceError):
    code = "INVALID_SEMANTIC_QUERY"
    status_code = 422


class EmbeddingProjectArchived(EmbeddingServiceError):
    code = "PROJECT_ARCHIVED"
    status_code = 409

    def __init__(self, project_id: uuid.UUID) -> None:
        super().__init__(
            "archived projects cannot use semantic search",
            details=[{"projectId": str(project_id)}],
        )


DEFAULT_MOCK_MODEL = "hash-384"
DEFAULT_MOCK_DIMENSIONS = 384
DEFAULT_OPENAI_MODEL = "text-embedding-3-small"
DEFAULT_OPENAI_SECRET_REF = "OPENAI_API_KEY"
_MAX_QUERY_LENGTH = 512
_MAX_RESULT_LIMIT = 100
_REINDEX_BATCH = 128
_REINDEX_MAX_OBJECTS = 50_000
_TOKEN_RE = re.compile(r"[a-z0-9]+")
_CJK_RE = re.compile(r"[\u4e00-\u9fff]+")

# pgvector cosine distance between an indexed embedding and a query vector.
# JSONB -> text is space-stripped so the pgvector input parser always accepts
# the value regardless of server-side text rendering.
_SEARCH_SQL = text(
    """
    SELECT e.object_id                        AS object_id,
           e.primary_key                      AS primary_key,
           replace(e.embedding::text, ' ', '')::vector
               <=> CAST(:query_vector AS vector) AS distance
    FROM object_embeddings e
    JOIN objects o ON o.id = e.object_id
    WHERE e.project_id = :project_id
      AND e.object_type = :object_type
      AND e.provider = :provider
      AND e.model = :model
      AND e.dimensions = :dimensions
      AND o.deleted_at IS NULL
    ORDER BY distance ASC, o.primary_key ASC
    LIMIT :limit
    """
)


@dataclass(frozen=True, slots=True)
class EmbeddingSettings:
    """Resolved embedding provider configuration for this process."""

    provider: str
    model: str
    dimensions: int
    base_url: str | None = None
    secret_ref: str | None = None


@dataclass(frozen=True, slots=True)
class SemanticHit:
    score: float
    view: ObjectView

    def to_dict(self) -> dict[str, Any]:
        return {
            "score": round(self.score, 6),
            "object": self.view.to_dict(),
        }


@dataclass(frozen=True, slots=True)
class SemanticSearchResult:
    object_type: str
    provider: str
    model: str
    dimensions: int
    limit: int
    indexed: int
    total: int
    items: tuple[SemanticHit, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return {
            "objectType": self.object_type,
            "provider": self.provider,
            "model": self.model,
            "dimensions": self.dimensions,
            "limit": self.limit,
            "indexed": self.indexed,
            "total": self.total,
            "items": [item.to_dict() for item in self.items],
        }


@dataclass(frozen=True, slots=True)
class ReindexReport:
    object_type: str
    provider: str
    model: str
    dimensions: int
    indexed: int
    total: int
    duration_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "objectType": self.object_type,
            "provider": self.provider,
            "model": self.model,
            "dimensions": self.dimensions,
            "indexed": self.indexed,
            "total": self.total,
            "durationMs": self.duration_ms,
        }


def embedding_settings_from_env(
    env: Mapping[str, str] | None = None,
) -> EmbeddingSettings:
    """Resolve embedding settings from environment variables."""

    source = os.environ if env is None else env
    provider = (source.get("ODP_EMBEDDING_PROVIDER") or "mock").strip().lower()
    if provider not in {"mock", "openai"}:
        raise EmbeddingInvalidConfig(
            "ODP_EMBEDDING_PROVIDER must be 'mock' or 'openai'",
            details=[{"provider": provider}],
        )
    if provider == "mock":
        raw_dimensions = (source.get("ODP_EMBEDDING_DIMENSIONS") or "").strip()
        if raw_dimensions:
            try:
                dimensions = int(raw_dimensions)
            except ValueError as exc:
                raise EmbeddingInvalidConfig(
                    "ODP_EMBEDDING_DIMENSIONS must be an integer",
                    details=[{"dimensions": raw_dimensions}],
                ) from exc
            if dimensions < 16 or dimensions > 4096:
                raise EmbeddingInvalidConfig(
                    "ODP_EMBEDDING_DIMENSIONS must be between 16 and 4096",
                    details=[{"dimensions": dimensions}],
                )
        else:
            dimensions = DEFAULT_MOCK_DIMENSIONS
        model = (source.get("ODP_EMBEDDING_MODEL") or "").strip() or DEFAULT_MOCK_MODEL
        return EmbeddingSettings(provider="mock", model=model, dimensions=dimensions)

    model = (source.get("ODP_EMBEDDING_MODEL") or "").strip() or DEFAULT_OPENAI_MODEL
    base_url = (source.get("ODP_EMBEDDING_BASE_URL") or "").strip() or None
    return EmbeddingSettings(
        provider="openai",
        model=model,
        dimensions=0,  # resolved from the provider response
        base_url=base_url,
        secret_ref=(source.get("ODP_EMBEDDING_SECRET_REF") or "").strip()
        or DEFAULT_OPENAI_SECRET_REF,
    )


class EmbeddingProvider(Protocol):
    """Text -> float vector backend."""

    @property
    def name(self) -> str: ...

    @property
    def model(self) -> str: ...

    @property
    def dimensions(self) -> int: ...

    def embed(self, texts: Sequence[str]) -> list[list[float]]: ...


def build_embedding_provider(settings: EmbeddingSettings) -> EmbeddingProvider:
    """Build the configured provider; secrets live in the environment."""

    if settings.provider == "mock":
        return MockHashEmbedding(settings.dimensions)
    secret_ref = settings.secret_ref or DEFAULT_OPENAI_SECRET_REF
    secret = (os.environ.get(secret_ref) or "").strip()
    if not secret:
        raise EmbeddingSecretMissing(
            "embedding secret is not configured",
            details=[{"secretRef": secret_ref}],
        )
    return OpenAIEmbeddings(settings, secret)


def hash_embed(texts: Sequence[str], dimensions: int) -> list[list[float]]:
    """Deterministic bag-of-tokens embedding via signed feature hashing.

    Tokens are ASCII words and CJK unigrams/bigrams; this gives strong literal
    overlap retrieval without any network or trained model. Identical text
    always yields an identical unit vector.
    """

    vectors: list[list[float]] = []
    for item in texts:
        vector = [0.0] * dimensions
        for token, weight in _tokenize(item or ""):
            digest = hashlib.sha1(token.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:8], "big") % dimensions
            sign = 1.0 if digest[8] % 2 == 0 else -1.0
            vector[bucket] += sign * weight
        norm = math.sqrt(sum(value * value for value in vector))
        if norm > 0:
            vector = [value / norm for value in vector]
        vectors.append(vector)
    return vectors


def _tokenize(value: str) -> list[tuple[str, float]]:
    lowered = value.lower()
    tokens: list[tuple[str, float]] = [(token, 1.0) for token in _TOKEN_RE.findall(lowered)]
    for chunk in _CJK_RE.findall(lowered):
        characters = list(chunk)
        tokens.extend((character, 1.0) for character in characters)
        tokens.extend(
            (left + right, 2.0) for left, right in zip(characters, characters[1:], strict=False)
        )
    return tokens


def vector_to_literal(vector: Sequence[float]) -> str:
    """Render a float vector as a pgvector input literal."""

    return "[" + ",".join(f"{value:.8g}" for value in vector) + "]"


class MockHashEmbedding:
    """Deterministic offline provider for tests and the demo."""

    name = "mock"

    def __init__(self, dimensions: int = DEFAULT_MOCK_DIMENSIONS) -> None:
        self._dimensions = dimensions

    @property
    def model(self) -> str:
        return DEFAULT_MOCK_MODEL

    @property
    def dimensions(self) -> int:
        return self._dimensions

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return hash_embed(texts, self._dimensions)


class OpenAIEmbeddings:
    """OpenAI-compatible embeddings endpoint (batched, fail loud)."""

    name = "openai"
    _BATCH = 100

    def __init__(self, settings: EmbeddingSettings, secret: str) -> None:
        self._settings = settings
        self._secret = secret
        self._url = f"{settings.base_url or 'https://api.openai.com/v1'}/embeddings"

    @property
    def model(self) -> str:
        return self._settings.model

    @property
    def dimensions(self) -> int:
        return self._settings.dimensions

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self._BATCH):
            chunk = list(texts[start : start + self._BATCH])
            vectors.extend(self._request(chunk))
        return vectors

    def _request(self, chunk: list[str]) -> list[list[float]]:
        try:
            response = httpx.post(
                self._url,
                headers={"Authorization": f"Bearer {self._secret}"},
                json={"model": self._settings.model, "input": chunk},
                timeout=30.0,
            )
        except httpx.HTTPError as exc:
            raise EmbeddingProviderError(
                "embedding request failed",
                details=[{"error": str(exc)}],
            ) from exc
        if response.status_code in {401, 403}:
            raise EmbeddingSecretMissing(
                "embedding provider rejected the secret",
                details=[{"status": response.status_code}],
            )
        if response.status_code != 200:
            raise EmbeddingProviderError(
                f"embedding provider returned HTTP {response.status_code}",
                details=[{"status": response.status_code}],
            )
        try:
            payload = response.json()
            data = payload["data"]
            if len(data) != len(chunk):
                raise ValueError("returned vector count differs from input count")
            vectors = [list(map(float, item["embedding"])) for item in data]
        except (KeyError, TypeError, ValueError) as exc:
            raise EmbeddingProviderError(
                "embedding provider returned an unexpected payload",
                details=[{"error": str(exc)}],
            ) from exc
        return vectors


def _source_text(
    label: str,
    primary_key: str,
    title: str,
    data: Mapping[str, Any],
    text_properties: Sequence[str],
) -> str:
    parts: list[str] = [label, primary_key, title]
    for name in text_properties:
        value = data.get(name)
        if isinstance(value, str) and value.strip():
            parts.append(value)
    return "\n".join(parts)


class SemanticSearchService:
    """Index and search object instances by semantic similarity."""

    def __init__(self, session: Session, settings: EmbeddingSettings | None = None) -> None:
        self.session = session
        self._fixed_settings = settings

    # -- public API ------------------------------------------------------

    def reindex_object_type(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
        *,
        batch_size: int = 128,
    ) -> ReindexReport:
        """Replace the embedding index for one object type in bounded batches."""

        require_role(principal, BUILDER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)
        shared_types = self._shared_types(version)
        text_properties = self._searchable_text_properties(type_index.config_json, shared_types)
        label = type_index.config_json.get("displayName") or object_type

        provider = build_embedding_provider(self._settings())

        started = time.perf_counter()
        # Replacing wholesale keeps the index consistent for the active
        # provider/model; rows from other providers/models go too.
        self.session.execute(
            delete(ObjectEmbedding).where(
                ObjectEmbedding.project_id == project.id,
                ObjectEmbedding.object_type == object_type,
            )
        )

        pending: list[ObjectEmbedding] = []
        dimensions = 0
        indexed = 0
        records = self.session.scalars(
            select(ObjectRecord)
            .where(
                ObjectRecord.project_id == project.id,
                ObjectRecord.object_type == object_type,
                ObjectRecord.deleted_at.is_(None),
            )
            .order_by(ObjectRecord.primary_key.asc())
            .limit(_REINDEX_MAX_OBJECTS)
        )
        for record in records:
            index_data = dict(record.data)
            for key in (CELL_MARKINGS_KEY, CELL_CLASSIFICATION_KEY):
                cell_labels = index_data.pop(key, None)
                if isinstance(cell_labels, dict):
                    for field in cell_labels:
                        index_data.pop(str(field), None)
            pending.append(
                ObjectEmbedding(
                    tenant_id=record.tenant_id,
                    project_id=record.project_id,
                    object_id=record.id,
                    object_type=record.object_type,
                    primary_key=record.primary_key,
                    provider=provider.name,
                    model=provider.model,
                    dimensions=0,
                    source_text=_source_text(
                        label,
                        record.primary_key,
                        record.title,
                        index_data,
                        text_properties,
                    ),
                    embedding=[],
                )
            )
            if len(pending) < batch_size:
                continue
            dimensions = self._materialize(pending, provider, dimensions)
            indexed += len(pending)
            self.session.add_all(pending)
            self.session.flush()
            pending = []
            if indexed >= 512:
                self.session.commit()
        if pending:
            dimensions = self._materialize(pending, provider, dimensions)
            indexed += len(pending)
            self.session.add_all(pending)
            self.session.flush()
        self.session.commit()

        return ReindexReport(
            object_type=object_type,
            provider=provider.name,
            model=provider.model,
            dimensions=dimensions,
            indexed=indexed,
            total=indexed,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )

    def stats(
        self,
        project_id: uuid.UUID,
        object_type: str,
        principal: Principal,
    ) -> dict[str, Any]:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        self._object_type_index(version, object_type)

        settings = self._settings()
        indexed = self._indexed_count(project, object_type, settings.provider, settings.model)
        total = self._alive_count(project, object_type)
        return {
            "objectType": object_type,
            "provider": settings.provider,
            "model": settings.model,
            "indexed": indexed,
            "total": total,
            "coverage": round(indexed / total, 4) if total else 1.0,
        }

    def index_object(
        self,
        project_id: uuid.UUID,
        object_type: str,
        primary_key: str,
        principal: Principal,
    ) -> dict[str, Any]:
        """Upsert or remove one object's embedding after a write."""

        require_role(principal, BUILDER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)
        shared_types = self._shared_types(version)
        text_properties = self._searchable_text_properties(type_index.config_json, shared_types)
        label = type_index.config_json.get("displayName") or object_type
        provider = build_embedding_provider(self._settings())

        existing = self.session.scalar(
            select(ObjectEmbedding).where(
                ObjectEmbedding.project_id == project.id,
                ObjectEmbedding.object_type == object_type,
                ObjectEmbedding.primary_key == primary_key,
                ObjectEmbedding.provider == provider.name,
                ObjectEmbedding.model == provider.model,
            )
        )
        record = self.session.scalar(
            select(ObjectRecord).where(
                ObjectRecord.project_id == project.id,
                ObjectRecord.object_type == object_type,
                ObjectRecord.primary_key == primary_key,
                ObjectRecord.deleted_at.is_(None),
            )
        )
        if record is None:
            if existing is not None:
                self.session.delete(existing)
                self.session.commit()
            return {"objectType": object_type, "primaryKey": primary_key, "action": "removed"}

        index_data = dict(record.data)
        for key in (CELL_MARKINGS_KEY, CELL_CLASSIFICATION_KEY):
            cell_labels = index_data.pop(key, None)
            if isinstance(cell_labels, dict):
                for field in cell_labels:
                    index_data.pop(str(field), None)
        text = _source_text(label, record.primary_key, record.title, index_data, text_properties)
        if existing is None:
            existing = ObjectEmbedding(
                tenant_id=record.tenant_id,
                project_id=project.id,
                object_id=record.id,
                object_type=object_type,
                primary_key=primary_key,
                provider=provider.name,
                model=provider.model,
                dimensions=0,
                source_text=text,
                embedding=[],
            )
            self.session.add(existing)
        else:
            existing.object_id = record.id
            existing.source_text = text
        dimensions = self._materialize([existing], provider, 0)
        existing.dimensions = dimensions
        self.session.commit()
        return {
            "objectType": object_type,
            "primaryKey": primary_key,
            "action": "indexed",
            "dimensions": dimensions,
        }

    def search(
        self,
        project_id: uuid.UUID,
        object_type: str,
        query: str,
        principal: Principal,
        *,
        limit: int = 10,
        min_score: float = 0.0,
    ) -> SemanticSearchResult:
        require_role(principal, MEMBER_ROLES)
        project = self._project(project_id, principal)
        version = self._require_published(project)
        type_index = self._object_type_index(version, object_type)

        message = (query or "").strip()
        if not message:
            raise SemanticInvalidQuery(
                "query must be a non-empty string",
                details=[{"field": "query"}],
            )
        if len(message) > _MAX_QUERY_LENGTH:
            raise SemanticInvalidQuery(
                "query is too long",
                details=[{"field": "query", "maxLength": _MAX_QUERY_LENGTH}],
            )
        if limit < 1 or limit > _MAX_RESULT_LIMIT:
            raise SemanticInvalidQuery(
                "limit must be between 1 and 100",
                details=[{"field": "limit"}],
            )
        if min_score < 0 or min_score > 1:
            raise SemanticInvalidQuery(
                "minScore must be between 0 and 1",
                details=[{"field": "minScore"}],
            )

        provider = build_embedding_provider(self._settings())
        vector = provider.embed([message])[0]
        dimensions = len(vector)

        rows = self.session.execute(
            _SEARCH_SQL,
            {
                "project_id": project.id,
                "object_type": object_type,
                "provider": provider.name,
                "model": provider.model,
                "dimensions": dimensions,
                "query_vector": vector_to_literal(vector),
                "limit": limit,
            },
        ).all()

        stored_dimensions = self.session.scalar(
            select(ObjectEmbedding.dimensions)
            .where(
                ObjectEmbedding.project_id == project.id,
                ObjectEmbedding.object_type == object_type,
                ObjectEmbedding.provider == provider.name,
                ObjectEmbedding.model == provider.model,
            )
            .limit(1)
        )
        indexed = self._indexed_count(project, object_type, provider.name, provider.model)
        total = self._alive_count(project, object_type)

        # Same provider/model but a different vector length means the stored
        # index must be rebuilt before this query vector is comparable.
        if not rows and stored_dimensions is not None and int(stored_dimensions) != dimensions:
            raise EmbeddingDimensionMismatch(
                expected_dimensions=dimensions,
                stored_dimensions=int(stored_dimensions),
                object_type=object_type,
            )

        ordered: list[tuple[uuid.UUID, float]] = []
        for row in rows:
            mapping = row._mapping
            score = 1.0 - float(mapping["distance"])
            if score >= min_score:
                ordered.append((mapping["object_id"], score))
        if not ordered:
            return SemanticSearchResult(
                object_type=object_type,
                provider=provider.name,
                model=provider.model,
                dimensions=dimensions,
                limit=limit,
                indexed=indexed,
                total=total,
                items=(),
            )

        records = self.session.scalars(
            select(ObjectRecord).where(ObjectRecord.id.in_([item[0] for item in ordered]))
        )
        records_by_id = {record.id: record for record in records}
        hits: list[SemanticHit] = []
        for object_id, score in ordered:
            record = records_by_id.get(object_id)
            if record is None:  # hard-deleted between query and hydration
                continue
            config = type_index.config_json
            if not object_allowed(principal, config):
                continue
            marked = apply_markings(
                apply_view_derived(
                    apply_cell_markings(ObjectView.from_record(record), principal),
                    config,
                ),
                config,
                principal,
            )
            if marked is None:
                continue
            hits.append(SemanticHit(score=score, view=marked))
        return SemanticSearchResult(
            object_type=object_type,
            provider=provider.name,
            model=provider.model,
            dimensions=dimensions,
            limit=limit,
            indexed=indexed,
            total=total,
            items=tuple(hits),
        )

    # -- internals -------------------------------------------------------

    def _materialize(
        self,
        pending: list[ObjectEmbedding],
        provider: EmbeddingProvider,
        dimensions: int,
    ) -> int:
        vectors = provider.embed([row.source_text for row in pending])
        expected = provider.dimensions or len(vectors[0]) if vectors else 0
        for row, vector in zip(pending, vectors, strict=False):
            if expected and len(vector) != expected:
                raise EmbeddingProviderError(
                    "embedding provider returned an unexpected vector length",
                )
            row.dimensions = len(vector)
            row.embedding = vector
        return dimensions or (len(vectors[0]) if vectors else 0)

    def _indexed_count(
        self,
        project: Project,
        object_type: str,
        provider_name: str,
        model: str,
    ) -> int:
        return int(
            self.session.scalar(
                select(func.count())
                .select_from(ObjectEmbedding)
                .where(
                    ObjectEmbedding.project_id == project.id,
                    ObjectEmbedding.object_type == object_type,
                    ObjectEmbedding.provider == provider_name,
                    ObjectEmbedding.model == model,
                )
            )
            or 0
        )

    def _alive_count(self, project: Project, object_type: str) -> int:
        return int(
            self.session.scalar(
                select(func.count())
                .select_from(ObjectRecord)
                .where(
                    ObjectRecord.project_id == project.id,
                    ObjectRecord.object_type == object_type,
                    ObjectRecord.deleted_at.is_(None),
                )
            )
            or 0
        )

    def _project(self, project_id: uuid.UUID, principal: Principal) -> Project:
        statement = select(Project).where(Project.id == project_id)
        if principal.tenant_id is not None:
            statement = statement.where(Project.tenant_id == principal.tenant_id)
        project = self.session.scalar(statement)
        if project is None:
            raise ProjectNotFound(project_id)
        if project.status != ProjectStatus.ACTIVE.value:
            raise EmbeddingProjectArchived(project_id)
        return project

    def _require_published(self, project: Project) -> OntologyVersion:
        version = self.session.scalar(
            select(OntologyVersion)
            .where(
                OntologyVersion.project_id == project.id,
                OntologyVersion.status == OntologyVersionStatus.PUBLISHED.value,
            )
            .order_by(OntologyVersion.version.desc())
            .limit(1)
        )
        if version is None:
            raise OntologyNotPublished(project.id)
        return version

    def _object_type_index(
        self,
        version: OntologyVersion,
        object_type: str,
    ) -> ObjectTypeIndex:
        index = self.session.scalar(
            select(ObjectTypeIndex).where(
                ObjectTypeIndex.version_id == version.id,
                ObjectTypeIndex.api_name == object_type,
            )
        )
        if index is None:
            raise EmbeddingServiceError(
                f"object type is not published in this project: {object_type}",
                details=[{"objectType": object_type}],
            )
        return index

    @staticmethod
    def _shared_types(version: OntologyVersion) -> dict[str, dict[str, Any]]:
        return shared_types_for(version)

    @staticmethod
    def _searchable_text_properties(
        config: Mapping[str, Any],
        shared_types: Mapping[str, dict[str, Any]],
    ) -> list[str]:
        properties = property_map(dict(config))
        return [
            name
            for name, item in properties.items()
            if not isinstance(item.get("derived"), dict)
            and item.get("sensitive") is not True
            and not item.get("classification")
            and not item.get("markings")
            and resolve_data_type(item.get("dataType"), dict(shared_types)).get("type")
            in _TEXT_TYPE_NAMES
        ]

    def _settings(self) -> EmbeddingSettings:
        return self._fixed_settings or embedding_settings_from_env()
