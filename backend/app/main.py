import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

import app.audit  # noqa: F401 — registers the audit flush hook
import app.models  # noqa: F401 — registers all model metadata
from app.config import settings
from app.migrate import run_migrations
from app.observability import RequestContextMiddleware, SecurityHeadersMiddleware, configure_logging, init_sentry
from app.routers import (
    calendar_router,
    cases_router,
    clients_router,
    documents_router,
    staff_router,
    time_router,
)
from app.routers.admin import router as admin_router
from app.routers.audit import router as audit_router
from app.routers.auth import router as auth_router
from app.routers.billing import router as billing_router
from app.routers.dashboard import router as dashboard_router
from app.routers.gcal import router as gcal_router
from app.routers.kyc import router as kyc_router
from app.routers.onboarding import router as onboarding_router
from app.routers.settings import router as settings_router

configure_logging()
init_sentry()


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Schema changes go through Alembic (backend/migrations). See app/migrate.py.
    if settings.RUN_MIGRATIONS_ON_STARTUP:
        await run_migrations()
    yield


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description="Multi-tenant law firm management API — LexPro",
    # Interactive API docs only outside production
    # Under /api so the same paths work behind Vercel (which routes /api/* to this service)
    # and behind the local Nginx proxy.
    docs_url=None if settings.ENVIRONMENT == "production" else "/api/docs",
    redoc_url=None if settings.ENVIRONMENT == "production" else "/api/redoc",
    openapi_url=None if settings.ENVIRONMENT == "production" else "/api/openapi.json",
    lifespan=lifespan,
)

# CORS — allow Next.js frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Total-Count", "X-Request-ID"],
)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RequestContextMiddleware)

# ── Routers ────────────────────────────────────────────────────────────────────
API = "/api/v1"

app.include_router(onboarding_router, prefix=API)
app.include_router(auth_router,      prefix=API)
app.include_router(dashboard_router, prefix=API)
app.include_router(clients_router,   prefix=API)
app.include_router(cases_router,     prefix=API)
app.include_router(billing_router,   prefix=API)
app.include_router(documents_router, prefix=API)
app.include_router(calendar_router,  prefix=API)
app.include_router(staff_router,     prefix=API)
app.include_router(time_router,      prefix=API)
app.include_router(settings_router,  prefix=API)
app.include_router(gcal_router,      prefix=API)
app.include_router(kyc_router,       prefix=API)
app.include_router(audit_router,     prefix=API)

# Destructive dev utilities: mounted only in development with ENABLE_ADMIN_ROUTES=true
if settings.admin_routes_enabled:
    app.include_router(admin_router, prefix=API)


@app.get("/", tags=["Health"])
async def root():
    return {"status": "ok", "app": settings.APP_NAME, "version": "1.0.0"}


@app.get("/health", tags=["Health"])
@app.get("/api/health", tags=["Health"])
async def health():
    """Liveness: the process is up."""
    return {"status": "healthy", "environment": settings.ENVIRONMENT}


@app.get("/api/health/ready", tags=["Health"])
async def ready():
    """Readiness: the database answers and the schema is at the latest migration.
    Used by the uptime monitor."""
    from fastapi.responses import JSONResponse
    from sqlalchemy import text

    from app.database import engine
    from app.migrate import head_revision

    started = time.perf_counter()
    try:
        async with engine.connect() as conn:
            current = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar()
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("lexpro.health").error("database check failed", exc_info=exc)
        return JSONResponse({"status": "unavailable", "database": "down"}, status_code=503)
    ok = current == head_revision()
    body = {"status": "ready" if ok else "degraded", "database": "up", "schema": current,
            "db_ms": round((time.perf_counter() - started) * 1000, 1), "release": settings.RELEASE or None}
    return JSONResponse(body, status_code=200 if ok else 503)
