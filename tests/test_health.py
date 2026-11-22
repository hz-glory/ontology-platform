from __future__ import annotations

from fastapi.testclient import TestClient

from odp_api.main import app
from odp_api.routers import health


def test_liveness() -> None:
    client = TestClient(app)
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["service"]
    assert response.json()["environment"]


def test_version_reports_environment() -> None:
    client = TestClient(app)
    response = client.get("/version")

    assert response.status_code == 200
    assert response.json()["version"]
    assert response.json()["environment"]


def test_request_id_is_echoed() -> None:
    client = TestClient(app)
    response = client.get("/healthz", headers={"X-Request-Id": "req_test_123"})

    assert response.headers["X-Request-Id"] == "req_test_123"


def test_readiness_ok(monkeypatch) -> None:
    monkeypatch.setattr(health, "check_database", lambda: None)
    client = TestClient(app)

    response = client.get("/readyz")

    assert response.status_code == 200
    assert response.json()["checks"]["database"] == "ok"


def test_readiness_fails_when_database_is_down(monkeypatch) -> None:
    def unavailable() -> None:
        raise RuntimeError("database unavailable")

    monkeypatch.setattr(health, "check_database", unavailable)
    client = TestClient(app)

    response = client.get("/readyz")

    assert response.status_code == 503
    assert response.json()["checks"]["database"] == "error"
