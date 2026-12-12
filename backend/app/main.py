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
    learning,
    meetings,
    outreach,
    workspace,
)
from app.core.config import get_settings
from app.core.logging import configure_logging
from app.core.ratelimit import identity, limiter
from app.core.security import CSRF_HEADER, CSRF_VALUE, SESSION_COOKIE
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

    limiter.configure(settings.rate_limit_writes_per_minute, settings.rate_limit_expensive_per_minute,
                      settings.redis_url)

    @app.middleware("http")
    async def rate_limit(request: Request, call_next):
        # Login has its own stricter limiter (per address and account); everything else that changes state is
        # counted per session.
        path = request.url.path
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and path.startswith("/api/") \
                and path != "/api/auth/login":
            ok, retry = limiter.hit(identity(request.cookies.get(SESSION_COOKIE),
                                             request.client.host if request.client else None), path)
            if not ok:
                return JSONResponse({"detail": "Too many requests. Wait a minute and try again."}, status_code=429,
                                    headers={"Retry-After": str(retry)})
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.exception_handler(Exception)
    async def unhandled(request: Request, exc: Exception):
        log.exception("unhandled error", extra={"context": {"path": request.url.path}})
        return JSONResponse({"detail": "Internal server error. The error has been logged."}, status_code=500)

    for r in (auth, campaigns, companies, contacts, drafts, outreach, meetings, learning, integrations, workspace,
              activity):
        app.include_router(r.router, prefix="/api")

    @app.get("/api/health", tags=["meta"])
    def health() -> dict:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok"}

    return app


app = create_app()
