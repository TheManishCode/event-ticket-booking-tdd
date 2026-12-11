"""Application factory and the routes that do not belong to a domain router."""

import logging
import os
from contextlib import asynccontextmanager
from typing import Annotated

from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.orm import Session
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.build_info import read_build_stamp
from app.core.config import get_settings
from app.core.db import get_session
from app.core.errors import (
    AppError,
    app_error_handler,
    http_error_handler,
    validation_error_handler,
)
from app.core.http import BodySizeLimitMiddleware, SecurityHeadersMiddleware
from app.core.logging import configure_logging
from app.core.reaper import Reaper
from app.routers import admin, ask, auth, bookings, events, holds, ticket_links
from app.routers import payments as payment_routes
from app.services import payments as payment_service


def _check_seat_arithmetic() -> None:
    """Say at startup whether any event's stored seats disagree with its rows.

    Logged, never corrected: an automatic fix would quietly agree with whatever
    the data already says, which is how a wrong number stays wrong.
    """
    from app.core.db import get_session_factory

    try:
        with get_session_factory()() as session:
            from app.services.reconciliation import check_availability

            mismatches = check_availability(session)
    except Exception:  # noqa: BLE001 - a check must never stop the app from starting
        logging.getLogger("app.reconcile").exception("seats_check_failed")
        return
    logging.getLogger("app.reconcile").info("seats_checked mismatched_events=%s", len(mismatches))


def _not_found() -> JSONResponse:
    """The API's own 404, in the same shape every other error uses."""
    return JSONResponse(
        status_code=404,
        content={"error": {"code": "NOT_FOUND", "message": "That endpoint does not exist."}},
    )


def _serve_frontend(app: FastAPI, dist: str, *, docs_served: bool) -> None:
    """Serve the built single-page app from this origin, after the API routes.

    One origin is what makes the session cookie first-party: a split origin puts
    the refresh cookie in the third-party bucket, which Safari blocks outright, so
    a visitor there would be signed out on every reload.

    The catch-all is registered last so a real API route always wins, and anything
    under /api that no route claimed answers with the API's own JSON 404 rather
    than the app shell: a mistyped endpoint should look like a missing endpoint,
    not like a page that quietly succeeded.
    """
    if not dist or not os.path.isdir(dist):
        return

    index = os.path.join(dist, "index.html")
    assets = os.path.join(dist, "assets")
    if os.path.isdir(assets):
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.api_route(
        "/{full_path:path}",
        methods=["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        include_in_schema=False,
    )
    async def spa(full_path: str, request: Request):
        # A write to a path no route claims is a path that does not exist, not a
        # method problem. Answering 405 here described a route that is not there,
        # and a client parsing the envelope got FastAPI's bare `detail` instead.
        if request.method not in ("GET", "HEAD"):
            return _not_found()
        if full_path.startswith("api/") or full_path == "api":
            return _not_found()
        # A closed docs route must be absent, not answered with the shell: the
        # shell returning 200 for /docs reads as "the docs are still published".
        if not docs_served and full_path.split("/")[0] in {"docs", "redoc", "openapi.json"}:
            return _not_found()
        # The shell is for a browser navigation. A client that asked for JSON is
        # told the path does not exist instead of being handed a page.
        accept = request.headers.get("accept", "")
        if accept and "text/html" not in accept and "*/*" not in accept:
            return _not_found()
        candidate = os.path.normpath(os.path.join(dist, full_path))
        # Anything that escapes the dist directory is not a file we serve.
        if full_path and candidate.startswith(os.path.abspath(dist)) and os.path.isfile(candidate):
            return FileResponse(candidate)
        # A client-side route such as /bookings has no file of its own.
        return FileResponse(index)


def create_app() -> FastAPI:
    settings = get_settings()
    settings.assert_startable()
    configure_logging()
    logger = logging.getLogger("app")
    logger.info(
        "app_starting environment=%s docs=%s holds=%s reaper=%s",
        settings.environment,
        settings.docs_enabled,
        settings.hold_enabled,
        settings.reaper_enabled,
    )
    if settings.demo_only_log_mail_bodies:
        logger.warning(
            "DEMO_ONLY_LOG_MAIL_BODIES is on: every message this app sends is written to "
            "this log in full, including password reset links. Anyone who can read these "
            "logs can reset any account. Only ENVIRONMENT=demo permits it; production "
            "refuses to start with it set, and demo keeps every production guard."
        )

    # The schema is a map of every route and payload, so it is served only in
    # development: outside it /docs, /redoc and /openapi.json do not exist.
    docs = settings.docs_enabled
    reaper = Reaper(interval_seconds=settings.reaper_interval_seconds)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # A backstop, not the mechanism: every read reaps as well, so a missed
        # tick costs nothing but a delay.
        if settings.reaper_enabled:
            reaper.start()
        _check_seat_arithmetic()
        try:
            yield
        finally:
            reaper.stop()

    app = FastAPI(
        lifespan=lifespan,
        title="Event Ticket Booking System",
        version="0.1.0",
        description="TDD kata submission for the Incubyte Software Craftsperson Apprenticeship.",
        docs_url="/docs" if docs else None,
        redoc_url="/redoc" if docs else None,
        openapi_url="/openapi.json" if docs else None,
    )
    app.add_exception_handler(AppError, app_error_handler)
    # A bad payload is a failure like any other: same envelope, and each field
    # named, so a form can point at the field instead of saying "something went
    # wrong".
    app.add_exception_handler(RequestValidationError, validation_error_handler)
    # A wrong method on a real path, and any refusal Starlette raises itself,
    # answer in this API's envelope rather than FastAPI's bare `detail`.
    app.add_exception_handler(StarletteHTTPException, http_error_handler)

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception):
        """A 500 leaves one line naming the route, and nothing about the caller."""
        logger.exception("unhandled_error method=%s route=%s", request.method, request.url.path)
        body = {"error": {"code": "INTERNAL_ERROR", "message": "Something went wrong. Try again."}}
        return JSONResponse(status_code=500, content=body)

    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_body_bytes)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type", "Idempotency-Key"],
        expose_headers=["Retry-After"],
        max_age=600,
    )

    app.include_router(auth.router)
    app.include_router(events.router)
    app.include_router(bookings.router)
    app.include_router(ticket_links.router)
    app.include_router(ask.router)
    app.include_router(admin.router)
    app.include_router(payment_routes.router)
    # Install the provider this environment asks for. "none" leaves the seam
    # empty, and a booking then says plainly that nothing was charged.
    payment_service.set_gateway(payment_service.gateway_from_settings())
    if settings.hold_enabled:
        app.include_router(holds.router)

    @app.get("/health", tags=["ops"])
    def health(session: Annotated[Session, Depends(get_session)]):
        """Say whether this process can actually serve, not just that it is running.

        A liveness answer that never touches a dependency is worse than none: it
        reports a healthy process while every request that needs the database is
        failing, so a probe keeps the broken instance in rotation. This asks the
        database a question it cannot answer from memory, and answers 503 naming
        the dependency that failed when it cannot.

        The check is one round trip with no query planner work, because a probe
        that gets expensive under load turns into the outage it is meant to catch.
        """
        try:
            session.execute(text("SELECT 1"))
        except Exception as exc:  # noqa: BLE001 - any failure here means "cannot serve"
            logger.warning("health_check_failed dependency=database error=%s", type(exc).__name__)
            return JSONResponse(
                status_code=503,
                content={"status": "unavailable", "checks": {"database": "unavailable"}},
            )
        return {"status": "ok", "checks": {"database": "ok"}}

    @app.get("/version", tags=["ops"])
    def version() -> dict:
        """Which build this process is: the commit and the build time, from the build.

        Read-only and unauthenticated on purpose, so a check from outside can ask
        a running host what it is instead of guessing from an asset filename. The
        values are baked into the image; nothing at run time can set them.
        """
        return read_build_stamp()

    # Registered last, after every route including /health and the optional hold
    # router: FastAPI matches in registration order, so a catch-all registered
    # earlier shadows every route added after it.
    _serve_frontend(app, settings.frontend_dist, docs_served=docs)

    return app


app = create_app()
