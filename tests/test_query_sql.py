"""Query Type SQL guard unit tests."""

from __future__ import annotations

import pytest

from odp_core.ontology.query_sql import QuerySqlError, validate_query_sql


def _code(sql: str, *, parameters: set[str] | None = None) -> str:
    with pytest.raises(QuerySqlError) as excinfo:
        validate_query_sql(sql, allowed_parameters=parameters)
    return excinfo.value.code


def test_select_is_allowed_and_reports_tables_and_binds() -> None:
    inspection = validate_query_sql(
        "SELECT primary_key, data->>'name' AS name "
        "FROM query_objects WHERE object_type = :objectType",
        allowed_parameters={"objectType"},
    )

    assert inspection.tables == ("query_objects",)
    assert inspection.bind_names == ("objectType",)


def test_with_cte_names_are_not_treated_as_tables() -> None:
    inspection = validate_query_sql(
        "WITH refunds AS ("
        "  SELECT primary_key FROM query_objects WHERE object_type = 'Refund'"
        "), decisions AS ("
        "  SELECT primary_key FROM query_objects WHERE object_type = 'RefundDecision'"
        ") "
        "SELECT refunds.primary_key FROM refunds JOIN decisions ON TRUE",
    )

    assert inspection.tables == ("query_objects",)
    assert inspection.bind_names == ()


def test_strings_and_comments_do_not_trigger_forbidden_keywords() -> None:
    inspection = validate_query_sql(
        "-- update objects is only a comment\n"
        "SELECT data->>'note' AS note /* delete from objects */\n"
        "FROM query_objects\n"
        "WHERE data->>'note' = 'insert into objects; drop table users'",
    )

    assert inspection.tables == ("query_objects",)


def test_dollar_quoted_strings_are_ignored() -> None:
    inspection = validate_query_sql(
        "SELECT $$delete from objects$$ AS note FROM query_objects",
    )

    assert inspection.tables == ("query_objects",)


def test_postgres_casts_are_not_bind_parameters() -> None:
    inspection = validate_query_sql(
        "SELECT (:fromDate)::date AS from_date FROM query_objects",
        allowed_parameters={"fromDate"},
    )

    assert inspection.bind_names == ("fromDate",)


def test_public_schema_qualification_is_allowed() -> None:
    inspection = validate_query_sql("SELECT * FROM public.query_objects")
    assert inspection.tables == ("query_objects",)


@pytest.mark.parametrize(
    "sql",
    [
        "DELETE FROM query_objects",
        "WITH removed AS (DELETE FROM query_objects RETURNING id) SELECT * FROM removed",
        "SELECT * FROM query_objects FOR UPDATE",
        "SELECT * FROM query_objects; SELECT 1",
        "SET statement_timeout = 0",
        "SELECT 1",
    ],
)
def test_non_read_only_or_out_of_contract_statements_are_rejected(sql: str) -> None:
    with pytest.raises(QuerySqlError):
        validate_query_sql(sql)


def test_forbidden_keyword_reports_a_specific_code() -> None:
    assert _code("DELETE FROM query_objects") == "QUERY_SQL_NOT_READ_ONLY"
    assert _code("WITH removed AS (DELETE FROM query_objects RETURNING id) "
                 "SELECT * FROM removed") == "QUERY_SQL_FORBIDDEN_KEYWORD"
    assert _code("SELECT * FROM query_objects; SELECT 1") == (
        "QUERY_SQL_MULTIPLE_STATEMENTS"
    )
    assert _code("SET statement_timeout = 0") == "QUERY_SQL_NOT_READ_ONLY"
    assert _code("SELECT 1") == "QUERY_SQL_NO_TABLE"


def test_tables_outside_the_allowlist_are_rejected() -> None:
    assert _code("SELECT * FROM objects") == "QUERY_SQL_FORBIDDEN_TABLE"
    assert _code("SELECT * FROM pg_catalog.pg_tables") == "QUERY_SQL_INVALID_TABLE"
    assert _code("SELECT * FROM other_schema.query_objects") == "QUERY_SQL_INVALID_TABLE"


def test_unknown_bind_parameters_are_rejected() -> None:
    assert (
        _code(
            "SELECT * FROM query_objects WHERE primary_key = :refundId",
            parameters={"otherId"},
        )
        == "QUERY_SQL_UNKNOWN_PARAMETER"
    )


def test_forbidden_server_functions_are_rejected() -> None:
    assert (
        _code("SELECT pg_read_file('/etc/passwd') AS value FROM query_objects")
        == "QUERY_SQL_FORBIDDEN_FUNCTION"
    )
    assert (
        _code("SELECT set_config('odp.project_id', 'x', true) AS value FROM query_objects")
        == "QUERY_SQL_FORBIDDEN_FUNCTION"
    )


def test_unterminated_literals_and_comments_are_rejected() -> None:
    assert _code("SELECT 'unterminated FROM query_objects") == "QUERY_SQL_UNTERMINATED"
    assert _code("SELECT 1 /* unterminated FROM query_objects") == (
        "QUERY_SQL_UNTERMINATED"
    )
    assert _code("SELECT $$unterminated FROM query_objects") == (
        "QUERY_SQL_UNTERMINATED"
    )
