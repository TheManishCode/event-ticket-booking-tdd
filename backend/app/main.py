"""Application factory and the routes that do not belong to a domain router."""

from fastapi import FastAPI

from app.core.errors import AppError, app_error_handler


def create_app() -> FastAPI:
    app = FastAPI(
        title="Event Ticket Booking System",
        version="0.1.0",
        description="TDD kata submission for the Incubyte Software Craftsperson Apprenticeship.",
    )
    app.add_exception_handler(AppError, app_error_handler)

    @app.get("/health", tags=["ops"])
    def health() -> dict:
        return {"status": "ok"}

    return app


app = create_app()
