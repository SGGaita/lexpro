from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.database import engine, Base
import app.models  # noqa: F401 — registers all model metadata
from app.routers.auth import router as auth_router
from app.routers.dashboard import router as dashboard_router
from app.routers.onboarding import router as onboarding_router
from app.routers.admin import router as admin_router
from app.routers import (
    clients_router, cases_router, billing_router,
    documents_router, calendar_router, staff_router, time_router,
)
from app.routers.settings import router as settings_router
from app.routers.gcal import router as gcal_router
from app.routers.kyc import router as kyc_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create all tables on startup (safe — skips existing tables)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # Enum values added after the first deploy. create_all doesn't alter existing
        # types; Alembic (#4) will own this. IF NOT EXISTS keeps it idempotent.
        for label in ("accounts", "compliance"):
            await conn.exec_driver_sql(f"ALTER TYPE userrole ADD VALUE IF NOT EXISTS '{label}'")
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
)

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

# Destructive dev utilities: mounted only in development with ENABLE_ADMIN_ROUTES=true
if settings.admin_routes_enabled:
    app.include_router(admin_router, prefix=API)


@app.get("/", tags=["Health"])
async def root():
    return {"status": "ok", "app": settings.APP_NAME, "version": "1.0.0"}


@app.get("/health", tags=["Health"])
@app.get("/api/health", tags=["Health"])
async def health():
    return {"status": "healthy", "environment": settings.ENVIRONMENT}
