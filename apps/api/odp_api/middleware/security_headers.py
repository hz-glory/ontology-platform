"""Conservative security response headers for private deployments.

Headers are intentionally compatible with the built-in Swagger UI (which uses
inline scripts and a CDN), so CSP only forbids framing/objects and fixes the
base URI rather than blocking documentation assets. HSTS is emitted only in
production; browsers ignore it over plain HTTP in development.
"""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.requests import Request
from starlette.responses import Response

HSTS_MAX_AGE_SECONDS = 31_536_000


def security_headers(*, is_production: bool) -> dict[str, str]:
    headers = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "strict-origin-when-cross-origin",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
        "Content-Security-Policy": (
            "default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'; "
            "form-action 'self'"
        ),
    }
    if is_production:
        headers["Strict-Transport-Security"] = (
            f"max-age={HSTS_MAX_AGE_SECONDS}; includeSubDomains"
        )
    return headers


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app, *, is_production: bool = False) -> None:  # noqa: ANN001
        super().__init__(app)
        self._headers = security_headers(is_production=is_production)

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        for name, value in self._headers.items():
            response.headers.setdefault(name, value)
        return response
