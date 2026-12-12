import logging

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.routers import (
    activity,
    auth,
    campaigns,
    companies,
    contacts,
    drafts,
    integrations,
    meetings,
    outreach,
    workspace,
)
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.security import CSRF_HEADER, CSRF_VALUE
from app.db.session import get_engine

log = logging.getLogger("sgos")


def create_app() -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(
        title="Sprinto Growth OS API",
        version="0.1.0",
        docs_url=None if settings.is_production else "/api/docs",
        openapi_url=None if settings.is_production else "/api/openapi.json",
    )

    @app.middleware("http")
    async def csrf_guard(request: Request, call_next):
        # State-changing requests must carry a custom header, which browsers cannot add cross-site
        # without a CORS preflight (and CORS is closed: the UI is served same-origin via proxy).
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.url.path.startswith("/api/"):
            if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
                return JSONResponse({"detail": "Missing CSRF header"}, status_code=403)
        return await call_next(request)

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error", extra={"context": {"path": request.url.path}})
        return JSONResponse({"detail": "Internal server error. The error has been logged."}, status_code=500)

    for r in (auth, campaigns, companies, contacts, drafts, outreach, meetings, integrations, workspace, activity):
        app.include_router(r.router, prefix="/api")

    @app.get("/api/health", tags=["meta"])
    def health() -> dict:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok"}

    return app


app = create_app()
