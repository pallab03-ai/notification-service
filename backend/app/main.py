"""FastAPI application entrypoint."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.v1 import api_router
from app.database import (
    dispose_engine,
    get_engine,
    get_session_factory,
)
from app.middleware import (
    RequestLoggingMiddleware,
    register_exception_handlers,
)


logger = logging.getLogger("app.main")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
   
    logger.info("startup: warming DB engine + session factory")
    get_engine()
    get_session_factory()
    try:
        yield
    finally:
        logger.info("shutdown: disposing DB engine")
        await dispose_engine()


def create_app() -> FastAPI:
    """Build the FastAPI instance with every cross-cutting concern wired."""
    app = FastAPI(
        title="Push Notification Backend",
        version="1.0.0",
        description=(
            "Production-grade push notification system: "
            "JWT-authenticated REST API + Firebase Admin SDK delivery."
        ),
        lifespan=lifespan,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
    )

  
    app.add_middleware(RequestLoggingMiddleware)

   
    register_exception_handlers(app)

    app.include_router(api_router, prefix="/api/v1")

    return app



app: FastAPI = create_app()
