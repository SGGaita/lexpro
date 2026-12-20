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
    _RECOVERY_CODES.clear()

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




_RECOVERY_CODES: dict[str, list[str]] = {}


def sign_in(c, email):
    """Log in. Roles that must use two-step verification enrol on first sign-in; later
    sign-ins use one of the recovery codes saved then (avoids reusing a TOTP step)."""
    c.cookies.clear()
    r = login(c, email)
    assert r.status_code == 200, r.text
    if r.json().get("status") == "mfa_required":
        codes = _RECOVERY_CODES.get(email)
        assert codes, f"{email} has two-step verification but no saved recovery codes"
        r = c.post("/api/v1/auth/mfa/verify", json={"code": codes.pop()}, headers=CSRF)
        assert r.status_code == 200, r.text
    elif r.json().get("mfa_setup_required"):
        secret = c.post("/api/v1/auth/mfa/setup", headers=CSRF).json()["secret"]
        r = c.post("/api/v1/auth/mfa/enable", json={"code": totp_code(secret, -1)}, headers=CSRF)
        assert r.status_code == 200, r.text
        _RECOVERY_CODES[email] = list(r.json()["recovery_codes"])
    return r.json()


def two_firms(ctx):
    """Two firms, each with an Admin and an Associate, and a full set of records in firm B.

    Returns {"a": {...ids}, "b": {...ids}}; firm A's admin is left signed in.
    """
    m = ctx["models"]
    a = make_firm(ctx, "Alpha Advocates", [("admin@alpha.ke", m.UserRole.admin), ("assoc@alpha.ke", m.UserRole.associate)])
    b = make_firm(ctx, "Beta & Co", [("admin@beta.ke", m.UserRole.admin), ("assoc@beta.ke", m.UserRole.associate)])
    c = ctx["client"]
    sign_in(c, "admin@beta.ke")
    ids = {"tenant": b["tenant_id"], "admin": b["admin@beta.ke"], "assoc": b["assoc@beta.ke"]}
    ids["client"] = c.post("/api/v1/clients", json={"name": "Beta Secret Client"}, headers=CSRF).json()["id"]
    ids["case"] = c.post("/api/v1/cases", json={"title": "Beta Secret Matter", "client_id": ids["client"]},
                         headers=CSRF).json()["id"]
    ids["invoice"] = c.post("/api/v1/billing", json={"number": "BETA-1", "client_id": ids["client"],
                                                     "items": [{"description": "Work", "hours": 1, "rate": 100}]}, headers=CSRF).json()["id"]
    ids["document"] = c.post("/api/v1/documents", json={"name": "beta-secret.pdf", "case_id": ids["case"]},
                             headers=CSRF).json()["id"]
    ids["event"] = c.post("/api/v1/calendar", json={"title": "Beta hearing", "date": "2027-04-01T09:00:00"},
                          headers=CSRF).json()["id"]
    ids["time"] = c.post("/api/v1/time", json={"hours": 1, "rate": 100, "description": "Beta work"},
                         headers=CSRF).json()["id"]
    assert c.put(f"/api/v1/kyc/{ids['client']}", json={"id_type": "Passport"}, headers=CSRF).status_code == 200
    assert all(ids.values()), ids
    sign_in(c, "admin@alpha.ke")
    return {"a": {"tenant": a["tenant_id"], "admin": a["admin@alpha.ke"]}, "b": ids}
