"""Shared Postgres test fixtures and helpers (see conftest.py)."""
import importlib
import os
import sys
import time

import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

TEST_DB = os.getenv("TEST_DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/lexpro_test")
CSRF = {"X-LexPro-CSRF": "1"}
PASSWORD = "Correct-Horse-9"


def reset_database(url: str) -> None:
    """Drop everything in the public schema (tables, enum types, alembic_version)."""
    import asyncio
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    async def go():
        engine = create_async_engine(url, poolclass=NullPool)
        try:
            async with engine.begin() as conn:
                await conn.exec_driver_sql("DROP SCHEMA public CASCADE")
                await conn.exec_driver_sql("CREATE SCHEMA public")
        finally:
            await engine.dispose()
    asyncio.run(go())


@pytest.fixture(scope="module")
def env():
    mp = pytest.MonkeyPatch()
    for k, v in {
        "ENVIRONMENT": "development", "DATABASE_URL": TEST_DB, "SECRET_KEY": "s" * 48,
        "ENCRYPTION_KEY": Fernet.generate_key().decode(), "DEBUG": "false",
        "UPLOAD_DIR": "/tmp/lexpro-test-uploads",
    }.items():
        mp.setenv(k, v)
    for mod in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[mod]
    reset_database(TEST_DB)  # the app's startup then builds the schema from migrations alone
    main = importlib.import_module("app.main")
    db = importlib.import_module("app.database")
    try:
        with TestClient(main.app) as c:  # runs startup (create_all)
            yield {"client": c, "app": main.app, "db": db, "models": importlib.import_module("app.models")}
    except OSError as exc:  # pragma: no cover
        pytest.skip(f"Postgres not available: {exc}")
    finally:
        mp.undo()


@pytest.fixture
def ctx(env):
    c = env["client"]
    c.cookies.clear()

    async def wipe():
        async with env["db"].engine.begin() as conn:
            names = ", ".join(t.name for t in env["db"].Base.metadata.sorted_tables)
            await conn.exec_driver_sql(f"TRUNCATE {names} CASCADE")
    c.portal.call(wipe)
    env["run"] = c.portal.call
    return env


def make_firm(ctx, name, users):
    """users: list of (email, role) — returns {"tenant_id":..., email: user_id}"""
    m = ctx["models"]
    from app.auth.jwt import hash_password
    hashed = hash_password(PASSWORD)

    async def go():
        async with ctx["db"].AsyncSessionLocal() as s:
            t = m.Tenant(name=name, color="#D4A843")
            s.add(t)
            await s.flush()
            out = {"tenant_id": t.id}
            for email, role in users:
                u = m.User(tenant_id=t.id, name=email.split("@")[0], email=email,
                           hashed_password=hashed, role=role)
                s.add(u)
                await s.flush()
                out[email] = u.id
            await s.commit()
            return out
    return ctx["run"](go)


def login(c, email, password=PASSWORD, **extra):
    return c.post("/api/v1/auth/login", json={"email": email, "password": password, **extra}, headers=CSRF)


def totp_code(secret, offset_steps=0):
    return pyotp.TOTP(secret).at(int(time.time()) + 30 * offset_steps)


def roles(ctx):
    return ctx["models"].UserRole




def sign_in(c, email):
    """Log in; for roles that must use two-step verification, enrol on the spot."""
    c.cookies.clear()
    r = login(c, email)
    assert r.status_code == 200, r.text
    if r.json().get("mfa_setup_required"):
        secret = c.post("/api/v1/auth/mfa/setup", headers=CSRF).json()["secret"]
        r = c.post("/api/v1/auth/mfa/enable", json={"code": totp_code(secret, -1)}, headers=CSRF)
        assert r.status_code == 200, r.text
    return r.json()
