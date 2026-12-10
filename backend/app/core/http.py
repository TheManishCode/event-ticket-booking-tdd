"""Response hardening applied to every request."""

from fastapi import Request
from starlette.middleware.base import BaseHTTPMiddleware, RequestResponseEndpoint
from starlette.responses import Response

CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "object-src 'none'; "
    "base-uri 'none'; "
    "form-action 'self'; "
    "frame-ancestors 'none'"
)
INTERACTIVE_DOCS_PATHS = ("/docs", "/redoc", "/openapi.json")
UNSAFE_ORIGIN_SCHEMES = {"http", "https"}


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    """Add the headers a browser needs to lock an API and its SPA down."""

    async def dispatch(self, request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "geolocation=(), microphone=(), camera=()")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        if not request.url.path.startswith(INTERACTIVE_DOCS_PATHS):
            response.headers.setdefault("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        # Every API response is dynamic, and a cached list is a stale seat
        # count: the list and the detail are different URLs, so a browser that
        # heuristically caches one shows two different numbers after a booking.
        if request.url.path.startswith("/api"):
            response.headers.setdefault("Cache-Control", "no-store")
        if _is_https(request):
            response.headers.setdefault(
                "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
            )
        return response


def _is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if forwarded in UNSAFE_ORIGIN_SCHEMES:
        return forwarded == "https"
    return request.url.scheme == "https"
