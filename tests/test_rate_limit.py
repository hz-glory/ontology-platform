"""Rate limiting and Prometheus counter tests."""

from __future__ import annotations

from fastapi import FastAPI, Request
from fastapi.responses import PlainTextResponse
from fastapi.testclient import TestClient

from odp_api.middleware.rate_limit import (
    Metrics,
    RateLimitMiddleware,
    RateLimits,
    classify,
)


def test_classify_routes() -> None:
    assert classify("/mcp") == "mcp"
    assert classify("/api/v1/mcp/tools") == "mcp"
    assert classify("/api/v1/projects/x/actions/Foo/execute") == "action"
    assert classify("/api/v1/projects/x/action-executions/y/execute") == "action"
    assert classify("/api/v1/projects/x/imports") == "import"
    assert classify("/api/v1/projects/x/objects/Order") == "api"


def test_sliding_window_and_metrics() -> None:
    app = FastAPI()
    metrics = Metrics()
    app.add_middleware(
        RateLimitMiddleware,
        limits=RateLimits(api_per_minute=2),
        metrics=metrics,
    )

    @app.get("/api/v1/echo")
    def echo() -> dict[str, str]:
        return {"ok": "yes"}

    @app.get("/metrics")
    def prometheus(request: Request) -> PlainTextResponse:
        return PlainTextResponse(metrics.prometheus())

    client = TestClient(app)
    first = client.get("/api/v1/echo")
    second = client.get("/api/v1/echo")
    third = client.get("/api/v1/echo")
    assert first.status_code == 200
    assert second.status_code == 200
    assert third.status_code == 429
    assert third.json()["error"]["code"] == "RATE_LIMITED"
    assert int(third.headers["Retry-After"]) >= 1
    assert first.headers["X-RateLimit-Limit"] == "2"

    body = client.get("/metrics").text
    assert "odp_http_requests_total 2" in body
    assert "odp_http_rate_limited_total 1" in body
    assert 'odp_http_responses_total{status="429"} 1' in body
