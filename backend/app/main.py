"""Application factory and the routes that do not belong to a domain router."""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import get_settings
from app.core.errors import AppError, app_error_handler
from app.core.http import SecurityHeadersMiddleware
from app.core.logging import configure_logging
from app.core.reaper import HoldReaper
from app.routers import ask, auth, bookings, events, holds, ticket_links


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

    # The schema is a map of every route and payload, so it is served only in
    # development: outside it /docs, /redoc and /openapi.json do not exist.
    docs = settings.docs_enabled
    reaper = HoldReaper(interval_seconds=settings.reaper_interval_seconds)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        # A backstop, not the mechanism: every read reaps as well, so a missed
        # tick costs nothing but a delay.
        if settings.reaper_enabled:
            reaper.start()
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

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, exc: Exception):
        """A 500 leaves one line naming the route, and nothing about the caller."""
        logger.exception("unhandled_error method=%s route=%s", request.method, request.url.path)
        body = {"error": {"code": "INTERNAL_ERROR", "message": "Something went wrong. Try again."}}
        return JSONResponse(status_code=500, content=body)

    app.add_middleware(SecurityHeadersMiddleware)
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
    if settings.hold_enabled:
        app.include_router(holds.router)

    @app.get("/health", tags=["ops"])
    def health() -> dict:
        return {"status": "ok"}

    return app


app = create_app()
