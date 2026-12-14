"""FastAPI application."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api import auth, insights, issues, projects
from app.api.middleware import ProtectionMiddleware
from app.config import get_settings
from app.logging_config import configure_logging
from app.services.accounts import bootstrap_admin
from app.services.remediation import WorkflowError

logger = logging.getLogger(__name__)


@asynccontextmanager
async def _lifespan(_: FastAPI) -> AsyncIterator[None]:
    bootstrap_admin(get_settings())
    yield


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    docs = settings.app_env != "production"
    app = FastAPI(
        title="CloudGuard AI",
        version="1.0.0",
        lifespan=_lifespan,
        docs_url="/api/docs" if docs else None,
        openapi_url="/api/openapi.json" if docs else None,
        redoc_url=None,
    )
    # One extra megabyte covers the multipart framing around the files.
    app.add_middleware(ProtectionMiddleware, max_body_bytes=settings.max_total_bytes + 1024 * 1024)

    @app.exception_handler(WorkflowError)
    def workflow_error(_: Request, exc: WorkflowError) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=409)

    @app.exception_handler(Exception)
    def unexpected_error(_: Request, exc: Exception) -> JSONResponse:
        logger.error("Unhandled error", exc_info=exc, extra={"event": "unhandled_error"})
        return JSONResponse({"detail": "Something went wrong. Try again."}, status_code=500)

    for module in (auth, projects, issues, insights):
        app.include_router(module.router, prefix="/api/v1")
    return app


app = create_app()
