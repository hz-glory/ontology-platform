from __future__ import annotations

from fastapi.testclient import TestClient

from odp_mcp.main import app


def test_mcp_health() -> None:
    client = TestClient(app)
    response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_mcp_is_explicitly_not_implemented() -> None:
    client = TestClient(app)
    response = client.post("/mcp", json={})

    assert response.status_code == 501
    assert response.json()["error"]["code"] == "MCP_NOT_IMPLEMENTED"
