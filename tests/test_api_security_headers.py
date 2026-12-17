"""Security response header tests for the private-deployment API."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from odp_api.main import app
from odp_api.middleware.security_headers import HSTS_MAX_AGE_SECONDS, security_headers


@pytest.fixture()
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def test_header_helper_is_production_aware() -> None:
    development = security_headers(is_production=False)
    production = security_headers(is_production=True)
    assert "Strict-Transport-Security" not in development
    assert production["Strict-Transport-Security"] == (
        f"max-age={HSTS_MAX_AGE_SECONDS}; includeSubDomains"
    )
    assert development["X-Content-Type-Options"] == "nosniff"
    assert development["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in development["Content-Security-Policy"]


def test_success_and_error_responses_carry_headers(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert response.headers["X-Request-Id"]

    missing = client.get("/api/v1/definitely-not-a-route")
    assert missing.status_code == 404
    assert missing.headers["X-Frame-Options"] == "DENY"
    assert missing.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"


def test_cors_preflight_is_not_broken(client: TestClient) -> None:
    response = client.options(
        "/api/v1/projects",
        headers={
            "Origin": "http://localhost:3000",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert response.status_code in {200, 204}
    assert response.headers["Access-Control-Allow-Origin"] == "http://localhost:3000"
    assert response.headers["X-Content-Type-Options"] == "nosniff"
