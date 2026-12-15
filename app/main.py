from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException

from app import logs
from app.auth import TokenVerifier
from app.errors import http_error, validation_error
from app.middleware import EdgeMiddleware
from app.routes import health, notes
from app.settings import Settings, get_settings


def create_app(settings: Settings | None = None, token_verifier: TokenVerifier | None = None) -> FastAPI:
    settings = settings or get_settings()
    logs.configure(settings.log_level)
    app = FastAPI(
        title="app",
        # No Swagger or ReDoc pages: they load scripts from a CDN, which the CSP doesn't allow. The OpenAPI
        # document stays available outside production, for clients and the ZAP scan.
        docs_url=None,
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )
    # Keys and the table are reached on the first request that needs them, so starting the app needs no network.
    app.state.token_verifier = token_verifier or TokenVerifier.from_settings(settings)
    app.state.notes = notes.PerThreadRepository(settings)
    app.add_middleware(EdgeMiddleware)
    app.add_exception_handler(HTTPException, http_error)
    app.add_exception_handler(RequestValidationError, validation_error)
    app.include_router(health.router)
    app.include_router(notes.router)
    return app


app = create_app()
