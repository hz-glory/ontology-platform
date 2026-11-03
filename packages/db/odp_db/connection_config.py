"""Resolve project connection records into SQLAlchemy targets."""

from __future__ import annotations

from typing import Any

from sqlalchemy import create_engine
from sqlalchemy.engine import URL, Engine
from sqlalchemy.pool import NullPool

from odp_db.models import Connection


class ConnectionConfigError(ValueError):
    """A connection record cannot be turned into a database target."""


def connection_dsn(connection: Connection) -> str:
    """Return the PostgreSQL DSN for a project connection."""

    config: dict[str, Any] = connection.config_json or {}
    dsn = config.get("dsn") or config.get("url")
    if isinstance(dsn, str) and dsn.strip():
        return dsn.strip()
    port = config.get("port")
    try:
        parsed_port = int(port) if port is not None else None
    except (TypeError, ValueError):
        parsed_port = None
    return URL.create(
        "postgresql+psycopg",
        username=config.get("username") or config.get("user"),
        password=config.get("password"),
        host=config.get("host"),
        port=parsed_port,
        database=config.get("database") or config.get("dbname"),
    ).render_as_string(hide_password=False)


def engine_for_connection(connection: Connection) -> Engine:
    """Build a short-lived engine for a PostgreSQL project connection."""

    if connection.type != "postgresql":
        raise ConnectionConfigError(
            f"connection {connection.name!r} is {connection.type!r}, not 'postgresql'"
        )
    try:
        return create_engine(
            connection_dsn(connection),
            poolclass=NullPool,
            pool_pre_ping=True,
        )
    except Exception as exc:  # pragma: no cover - defensive
        raise ConnectionConfigError(str(exc)) from exc


__all__ = [
    "ConnectionConfigError",
    "connection_dsn",
    "engine_for_connection",
]
