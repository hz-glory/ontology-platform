"""Lightweight API/MCP rate limiting and process metrics (P1-8)."""

from __future__ import annotations

import hashlib
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field

from fastapi import Request
from fastapi.responses import JSONResponse, Response
from starlette.middleware.base import BaseHTTPMiddleware


@dataclass(frozen=True, slots=True)
class RateLimits:
    api_per_minute: int = 600
    mcp_per_minute: int = 60
    action_per_minute: int = 10
    import_per_hour: int = 5
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class RateRule:
    kind: str
    limit: int
    window_seconds: int


def classify(path: str) -> str:
    if path == "/mcp" or path.startswith("/api/v1/mcp") or path.startswith("/mcp/"):
        return "mcp"
    if "/action-executions/" in path and path.endswith("/execute"):
        return "action"
    if "/actions/" in path and path.endswith("/execute"):
        return "action"
    if "/imports" in path:
        return "import"
    return "api"


def _client_key(request: Request) -> str:
    for header in ("x-api-key", "authorization"):
        value = request.headers.get(header)
        if value:
            return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]
    client = request.client.host if request.client else "unknown"
    return f"ip:{client}"


@dataclass(slots=True)
class Metrics:
    requests: int = 0
    rate_limited: int = 0
    by_status: dict[str, int] = field(default_factory=dict)

    def prometheus(self) -> str:
        lines = [
            "# HELP odp_http_requests_total Total HTTP requests handled by the API.",
            "# TYPE odp_http_requests_total counter",
            f"odp_http_requests_total {self.requests}",
            "# HELP odp_http_rate_limited_total Requests rejected by rate limiting.",
            "# TYPE odp_http_rate_limited_total counter",
            f"odp_http_rate_limited_total {self.rate_limited}",
            "# HELP odp_http_responses_total Responses by status code.",
            "# TYPE odp_http_responses_total counter",
        ]
        for status, count in sorted(self.by_status.items()):
            lines.append(f'odp_http_responses_total{{status="{status}"}} {count}')
        return "\n".join(lines) + "\n"


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Sliding-window limiter plus counters exposed at ``/metrics``."""

    def __init__(
        self,
        app,
        limits: RateLimits | None = None,
        metrics: Metrics | None = None,
    ) -> None:
        super().__init__(app)
        self.limits = limits or RateLimits()
        self.metrics = metrics or Metrics()
        self._buckets: dict[tuple[str, str], deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _rule(self, kind: str) -> RateRule:
        if kind == "mcp":
            return RateRule("mcp", self.limits.mcp_per_minute, 60)
        if kind == "action":
            return RateRule("action", self.limits.action_per_minute, 60)
        if kind == "import":
            return RateRule("import", self.limits.import_per_hour, 3600)
        return RateRule("api", self.limits.api_per_minute, 60)

    async def dispatch(self, request: Request, call_next) -> Response:
        if not self.limits.enabled:
            return await call_next(request)
        if request.url.path in {"/healthz", "/readyz", "/version", "/metrics"}:
            return await call_next(request)
        kind = classify(request.url.path)
        rule = self._rule(kind)
        key = (_client_key(request), kind)
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets[key]
            while bucket and now - bucket[0] >= rule.window_seconds:
                bucket.popleft()
            if len(bucket) >= rule.limit:
                self.metrics.rate_limited += 1
                self.metrics.by_status["429"] = self.metrics.by_status.get("429", 0) + 1
                retry_after = max(1, int(rule.window_seconds - (now - bucket[0])))
                return JSONResponse(
                    {
                        "error": {
                            "code": "RATE_LIMITED",
                            "message": f"{rule.kind} rate limit exceeded",
                            "details": [{"limit": rule.limit, "windowSeconds": rule.window_seconds}],
                        }
                    },
                    status_code=429,
                    headers={"Retry-After": str(retry_after)},
                )
            bucket.append(now)
            self.metrics.requests += 1

        response = await call_next(request)
        with self._lock:
            self.metrics.by_status[str(response.status_code)] = (
                self.metrics.by_status.get(str(response.status_code), 0) + 1
            )
        response.headers["X-RateLimit-Limit"] = str(rule.limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, rule.limit - len(self._buckets[key])))
        return response
