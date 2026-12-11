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
            response.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        return response


def _is_https(request: Request) -> bool:
    forwarded = request.headers.get("x-forwarded-proto", "").split(",")[0].strip().lower()
    if forwarded in UNSAFE_ORIGIN_SCHEMES:
        return forwarded == "https"
    return request.url.scheme == "https"


class BodySizeLimitMiddleware:
    """Refuse a request body bigger than the app will ever need to read.

    Without a cap, one client decides how much memory the process spends: a
    declared Content-Length is believed, and a body that keeps arriving is read
    to the end before anything gets to judge it. This refuses both, before the
    route does any work.

    The declared length is checked first, which is every ordinary client. A body
    that arrives without one (chunked) is counted as it is read, and the moment
    the count passes the cap the middleware answers 413 itself and hands the app
    a disconnect, so a route cannot go on to act on a body it never received in
    full. The answer is in the app's own error envelope, so a client sees the
    same shape as every other failure.
    """

    def __init__(self, app, *, max_bytes: int) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        declared = _declared_length(scope)
        if declared is not None and declared > self.max_bytes:
            await _too_large(send)
            return

        read = 0
        refused = False

        async def counted_receive():
            nonlocal read, refused
            message = await receive()
            if message["type"] == "http.request" and not refused:
                read += len(message.get("body", b""))
                if read > self.max_bytes:
                    refused = True
                    await _too_large(send)
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message):
            # Once the 413 has gone out, whatever the route sends next is a second
            # response to a request that was already answered.
            if not refused:
                await send(message)

        await self.app(scope, counted_receive, guarded_send)


def _declared_length(scope) -> int | None:
    for name, value in scope.get("headers", []):
        if name == b"content-length":
            try:
                return int(value)
            except ValueError:
                return None
    return None


async def _too_large(send) -> None:
    import json

    body = json.dumps(
        {
            "error": {
                "code": "PAYLOAD_TOO_LARGE",
                "message": "That request body is larger than this service accepts.",
            }
        }
    ).encode()
    await send(
        {
            "type": "http.response.start",
            "status": 413,
            "headers": [
                (b"content-type", b"application/json"),
                (b"content-length", str(len(body)).encode()),
            ],
        }
    )
    await send({"type": "http.response.body", "body": body})
