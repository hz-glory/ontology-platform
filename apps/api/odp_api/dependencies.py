"""Shared FastAPI dependencies for authentication and ontology services."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from odp_api.errors import ApiError
from odp_core.auth import Principal, current_principal
from odp_db.ontology_service import OntologyService
from odp_db.session import get_session


def get_principal() -> Principal:
    """Resolve the request principal through the auth boundary."""

    return current_principal()


def get_ontology_service(
    session: Annotated[Session, Depends(get_session)],
) -> OntologyService:
    return OntologyService(session)


def require_if_match(
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> int:
    revision = parse_if_match(if_match)
    if revision is None:
        raise ApiError(
            "IF_MATCH_REQUIRED",
            "If-Match is required for draft mutations",
            details=[{"header": "If-Match"}],
        )
    return revision


def optional_if_match(
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> int | None:
    return parse_if_match(if_match)


def parse_if_match(value: str | None) -> int | None:
    if value is None or not value.strip():
        return None
    candidate = value.strip()
    if candidate.startswith("W/"):
        candidate = candidate[2:].strip()
    if len(candidate) >= 2 and candidate.startswith('"') and candidate.endswith('"'):
        candidate = candidate[1:-1]
    if "," in candidate:
        raise ApiError("INVALID_IF_MATCH", "If-Match must contain one revision")
    try:
        revision = int(candidate)
    except ValueError as exc:
        raise ApiError("INVALID_IF_MATCH", "If-Match must be a draft revision") from exc
    if revision < 1:
        raise ApiError("INVALID_IF_MATCH", "If-Match must be a positive draft revision")
    return revision


SessionDep = Annotated[Session, Depends(get_session)]
PrincipalDep = Annotated[Principal, Depends(get_principal)]
OntologyServiceDep = Annotated[OntologyService, Depends(get_ontology_service)]
RequiredRevision = Annotated[int, Depends(require_if_match)]
OptionalRevision = Annotated[int | None, Depends(optional_if_match)]
