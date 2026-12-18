"""Tests for bilingual API error messages (stage C i18n base)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.main import app
from odp_core.i18n import locale_from_header, translate_error


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def test_locale_negotiation() -> None:
    assert locale_from_header(None) == "zh"
    assert locale_from_header("en-US,en;q=0.9") == "en"
    assert locale_from_header("zh-CN,zh;q=0.9") == "zh"
    assert locale_from_header("fr-FR") == "zh"
    assert translate_error("NOT_FOUND", "not found", "en") == "Resource not found"
    assert translate_error("NOT_FOUND", "not found", "zh") == "资源不存在"
    assert translate_error("SOME_NEW_CODE", "dynamic message", "en") == "dynamic message"


def test_error_messages_follow_accept_language(client: TestClient) -> None:
    english = client.get("/api/v1/no-such-route", headers={"Accept-Language": "en-US,en;q=0.9"})
    assert english.status_code == 404
    assert english.json()["error"]["message"] == "Resource not found"
    assert english.headers["X-Locale"] == "en"

    chinese = client.get("/api/v1/no-such-route", headers={"Accept-Language": "zh-CN"})
    assert chinese.json()["error"]["message"] == "资源不存在"
    assert chinese.headers["X-Locale"] == "zh"
