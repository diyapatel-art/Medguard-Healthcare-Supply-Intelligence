"""FastAPI application entrypoint for MEDGUARD."""

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import OperationalError

from app.api.routes import (
    audit,
    auth,
    deliveries,
    facilities,
    health,
    intelligence,
    inventory,
    simulations,
    transfers,
    truth_engine,
)
from app.core.config import get_settings
from app.core.rate_limit import RateLimitMiddleware


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.env.lower() == "production" and (
        settings.secret_key.startswith("dev-only-") or len(settings.secret_key) < 32
    ):
        raise RuntimeError(
            "MEDGUARD_SECRET_KEY must be configured with a strong >= 32 character secret in production."
        )
    if settings.env.lower() == "production" and settings.is_sqlite:
        raise RuntimeError(
            "SQLite cannot be used when MEDGUARD_ENV=production. Configure a PostgreSQL MEDGUARD_DATABASE_URL."
        )

    app = FastAPI(
        title="MEDGUARD — Healthcare Supply Resilience Intelligence Platform",
        description=(
            "Decision-support and supply resilience API for essential medicines. "
            "All demonstration data is synthetic and clearly labeled."
        ),
        version="0.1.0",
        docs_url="/docs",
        redoc_url="/redoc",
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_origin_regex=settings.cors_origin_regex or None,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )
    app.add_middleware(RateLimitMiddleware)

    @app.exception_handler(OperationalError)
    async def safe_db_unavailable_handler(_request: Request, _exc: OperationalError):
        return JSONResponse(
            status_code=503,
            content={
                "detail": "Database service is currently unavailable. Start PostgreSQL or verify MEDGUARD_DATABASE_URL."
            },
        )

    @app.exception_handler(Exception)
    async def safe_unhandled_exception_handler(_request: Request, _exc: Exception):
        # Never expose raw stack traces or internal DB details to clients
        return JSONResponse(
            status_code=500,
            content={"detail": "An unexpected internal error occurred."},
        )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(facilities.router)
    app.include_router(inventory.router)
    app.include_router(truth_engine.router)
    app.include_router(intelligence.router)
    app.include_router(simulations.router)
    app.include_router(transfers.router)
    app.include_router(deliveries.router)
    app.include_router(audit.router)

    return app


app = create_app()
