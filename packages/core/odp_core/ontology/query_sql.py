"""Guardrails for read-only Query Type SQL.

Query Type SQL runs against the platform data store, so the contract is
deliberately conservative:

* one statement, starting with ``SELECT`` or ``WITH``;
* only the project-scoped query views may be read;
* only declared input parameters may be bound;
* no data-changing keywords, transaction control, or server-side file/OS
  functions.

The database is additionally asked to run the statement in a read-only
transaction with a statement timeout. This module is pure validation so both
pack publishing and runtime execution can share it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

DEFAULT_QUERY_TABLES = frozenset({"query_objects", "query_object_links"})

_FORBIDDEN_KEYWORDS = frozenset(
    {
        "ALTER",
        "ANALYZE",
        "BEGIN",
        "CALL",
        "CLUSTER",
        "COMMENT",
        "COMMIT",
        "COPY",
        "CREATE",
        "DEALLOCATE",
        "DELETE",
        "DISCARD",
        "DO",
        "DROP",
        "EXECUTE",
        "EXPLAIN",
        "GRANT",
        "INSERT",
        "LISTEN",
        "LOAD",
        "LOCK",
        "MERGE",
        "NOTIFY",
        "PREPARE",
        "REFRESH",
        "REINDEX",
        "RELEASE",
        "RESET",
        "REVOKE",
        "ROLLBACK",
        "SAVEPOINT",
        "SET",
        "TRUNCATE",
        "UNLISTEN",
        "UPDATE",
        "VACUUM",
    }
)

_FORBIDDEN_FUNCTIONS = frozenset(
    {
        "current_setting",
        "dblink",
        "lo_export",
        "lo_import",
        "pg_cancel_backend",
        "pg_ls_dir",
        "pg_read_binary_file",
        "pg_read_file",
        "pg_stat_file",
        "pg_terminate_backend",
        "set_config",
    }
)

_KEYWORD_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\b")
_FUNCTION_RE = re.compile(r"\b([A-Za-z_][A-Za-z0-9_]*)\s*\(")
_BIND_RE = re.compile(r"(?<![:\w$]):([A-Za-z_][A-Za-z0-9_]*)")
_IDENT = r'(?:"(?:[^"]|"")*"|[A-Za-z_][A-Za-z0-9_]*)'
_TABLE_RE = re.compile(rf"\b(?:from|join)\s+({_IDENT}(?:\s*\.\s*{_IDENT})?)", re.IGNORECASE)
_CTE_RE = re.compile(
    rf"(?:\bwith|,)\s+(?:recursive\s+)?({_IDENT})\s+as\s+"
    r"(?:not\s+materialized\s+)?\(",
    re.IGNORECASE,
)


class QuerySqlError(ValueError):
    """A Query Type SQL statement violates the runtime contract."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class QuerySqlInspection:
    """Facts derived from a validated Query Type SQL statement."""

    sql: str
    tables: tuple[str, ...]
    bind_names: tuple[str, ...]


def validate_query_sql(
    sql: str,
    *,
    allowed_parameters: frozenset[str] | set[str] | None = None,
    allowed_tables: frozenset[str] | set[str] = DEFAULT_QUERY_TABLES,
) -> QuerySqlInspection:
    """Validate one read-only SQL statement and return its bind/table metadata."""

    if not isinstance(sql, str) or not sql.strip():
        raise QuerySqlError("QUERY_SQL_EMPTY", "query SQL must not be empty")

    cleaned = _strip_sql_noise(sql)
    statement = _single_statement(cleaned)
    _reject_forbidden_tokens(statement)
    tables = _referenced_tables(statement)
    _check_tables(tables, {_unquote(name) for name in allowed_tables})
    if not tables:
        raise QuerySqlError(
            "QUERY_SQL_NO_TABLE",
            "query SQL must read query_objects or query_object_links",
        )
    binds = _bind_names(statement)

    if allowed_parameters is not None:
        declared = {str(name) for name in allowed_parameters}
        unknown = sorted(name for name in binds if name not in declared)
        if unknown:
            raise QuerySqlError(
                "QUERY_SQL_UNKNOWN_PARAMETER",
                "query SQL binds undeclared parameters: " + ", ".join(unknown),
            )

    return QuerySqlInspection(
        sql=sql.strip(),
        tables=tuple(sorted(tables)),
        bind_names=tuple(sorted(binds)),
    )


def _single_statement(cleaned: str) -> str:
    statement = cleaned.strip()
    if not statement:
        raise QuerySqlError("QUERY_SQL_EMPTY", "query SQL must not be empty")
    if statement.endswith(";"):
        statement = statement[:-1].rstrip()
    if ";" in statement:
        raise QuerySqlError(
            "QUERY_SQL_MULTIPLE_STATEMENTS",
            "query SQL must contain exactly one statement",
        )
    match = _KEYWORD_RE.match(statement)
    if match is None or match.group(1).upper() not in {"SELECT", "WITH"}:
        raise QuerySqlError(
            "QUERY_SQL_NOT_READ_ONLY",
            "query SQL must start with SELECT or WITH",
        )
    return statement


def _reject_forbidden_tokens(statement: str) -> None:
    for match in _KEYWORD_RE.finditer(statement):
        keyword = match.group(1).upper()
        if keyword in _FORBIDDEN_KEYWORDS:
            raise QuerySqlError(
                "QUERY_SQL_FORBIDDEN_KEYWORD",
                f"query SQL contains forbidden keyword {keyword}",
            )

    lowered = statement.lower()
    for match in _FUNCTION_RE.finditer(lowered):
        function = match.group(1)
        if function in _FORBIDDEN_FUNCTIONS:
            raise QuerySqlError(
                "QUERY_SQL_FORBIDDEN_FUNCTION",
                f"query SQL calls forbidden function {function}",
            )


def _referenced_tables(statement: str) -> set[str]:
    ctes = {_unquote(match.group(1)) for match in _CTE_RE.finditer(statement)}
    tables: set[str] = set()
    for match in _TABLE_RE.finditer(statement):
        parts = [_unquote(part.strip()) for part in _split_qualified(match.group(1))]
        if not parts:
            continue
        if len(parts) > 2:
            raise QuerySqlError(
                "QUERY_SQL_INVALID_TABLE",
                f"unsupported table reference: {match.group(1)}",
            )
        if len(parts) == 2 and parts[0].lower() != "public":
            raise QuerySqlError(
                "QUERY_SQL_INVALID_TABLE",
                f"query SQL may only read the public schema: {match.group(1)}",
            )
        name = parts[-1]
        if name in ctes:
            continue
        tables.add(name)
    return tables


def _check_tables(tables: set[str], allowed: set[str]) -> None:
    forbidden = sorted(table for table in tables if table not in allowed)
    if forbidden:
        raise QuerySqlError(
            "QUERY_SQL_FORBIDDEN_TABLE",
            "query SQL reads tables outside the query allowlist: "
            + ", ".join(forbidden),
        )


def _bind_names(statement: str) -> set[str]:
    return set(_BIND_RE.findall(statement))


def _split_qualified(value: str) -> list[str]:
    parts: list[str] = []
    current: list[str] = []
    quoted = False
    index = 0
    while index < len(value):
        char = value[index]
        if char == '"':
            quoted = not quoted
            current.append(char)
        elif char == "." and not quoted:
            parts.append("".join(current))
            current = []
        else:
            current.append(char)
        index += 1
    parts.append("".join(current))
    return parts


def _unquote(value: str) -> str:
    candidate = value.strip()
    if len(candidate) >= 2 and candidate.startswith('"') and candidate.endswith('"'):
        return candidate[1:-1].replace('""', '"')
    return candidate


def _strip_sql_noise(sql: str) -> str:
    """Blank out comments and string literals before token inspection."""

    output = list(sql)
    index = 0
    length = len(sql)
    while index < length:
        char = sql[index]
        following = sql[index + 1] if index + 1 < length else ""
        if char == "-" and following == "-":
            output[index] = output[index + 1] = " "
            index += 2
            while index < length and sql[index] != "\n":
                output[index] = " "
                index += 1
            continue
        if char == "/" and following == "*":
            output[index] = output[index + 1] = " "
            index += 2
            closed = False
            while index < length:
                if sql[index] == "*" and index + 1 < length and sql[index + 1] == "/":
                    output[index] = output[index + 1] = " "
                    index += 2
                    closed = True
                    break
                output[index] = "\n" if sql[index] == "\n" else " "
                index += 1
            if not closed:
                raise QuerySqlError(
                    "QUERY_SQL_UNTERMINATED",
                    "query SQL contains an unterminated block comment",
                )
            continue
        if char == "'":
            output[index] = " "
            index += 1
            closed = False
            while index < length:
                if sql[index] == "'":
                    if index + 1 < length and sql[index + 1] == "'":
                        output[index] = output[index + 1] = " "
                        index += 2
                        continue
                    output[index] = " "
                    index += 1
                    closed = True
                    break
                output[index] = "\n" if sql[index] == "\n" else " "
                index += 1
            if not closed:
                raise QuerySqlError(
                    "QUERY_SQL_UNTERMINATED",
                    "query SQL contains an unterminated string literal",
                )
            continue
        if char == "$":
            tag_match = re.match(r"\$[A-Za-z_][A-Za-z0-9_]*\$|\$\$", sql[index:])
            if tag_match is not None:
                tag = tag_match.group(0)
                end = sql.find(tag, index + len(tag))
                if end < 0:
                    raise QuerySqlError(
                        "QUERY_SQL_UNTERMINATED",
                        "query SQL contains an unterminated dollar-quoted string",
                    )
                for position in range(index, end + len(tag)):
                    output[position] = "\n" if sql[position] == "\n" else " "
                index = end + len(tag)
                continue
        index += 1
    return "".join(output)
