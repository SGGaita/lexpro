"""Integration tests for issue #2 (Auth hardening). Need Postgres: TEST_DATABASE_URL,
default postgresql+asyncpg://postgres:postgres@localhost:5432/lexpro_test."""
import importlib
import os
import sys
import time
from datetime import timedelta

import pyotp
import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

TEST_DB = os.getenv("TEST_DATABASE_URL", "postgresql+asyncpg://postgres:postgres@localhost:5432/lexpro_test")
CSRF = {"X-LexPro-CSRF": "1"}
PASSWORD = "Correct-Horse-9"


@pytest.fixture(scope="module")
def env():
    mp = pytest.MonkeyPatch()
    for k, v in {
        "ENVIRONMENT": "development", "DATABASE_URL": TEST_DB, "SECRET_KEY": "s" * 48,
        "ENCRYPTION_KEY": Fernet.generate_key().decode(), "DEBUG": "false",
    }.items():
        mp.setenv(k, v)
    for mod in [m for m in sys.modules if m == "app" or m.startswith("app.")]:
        del sys.modules[mod]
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


# ── Cookies, CSRF ─────────────────────────────────────────────────────────────

def test_login_sets_httponly_cookies_and_returns_no_token(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("assoc@alpha.co.ke", roles(ctx).associate)])
    r = login(c, "assoc@alpha.co.ke")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok" and "access_token" not in body and body["mfa_setup_required"] is False
    set_cookies = r.headers.get_list("set-cookie")
    access = next(h for h in set_cookies if h.startswith("lexpro_access="))
    refresh = next(h for h in set_cookies if h.startswith("lexpro_refresh="))
    for header in (access, refresh):
        assert "HttpOnly" in header and "SameSite=lax" in header
    assert "Path=/api;" in access and "Path=/api/v1/auth" in refresh
    assert c.get("/api/v1/auth/session").json()["user"]["email"] == "assoc@alpha.co.ke"
    assert c.get("/api/v1/clients").status_code == 200


def test_csrf_header_required_for_cookie_writes(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("assoc@alpha.co.ke", roles(ctx).associate)])
    assert c.post("/api/v1/auth/login", json={"email": "assoc@alpha.co.ke", "password": PASSWORD}).status_code == 403
    assert login(c, "assoc@alpha.co.ke").status_code == 200
    r = c.post("/api/v1/clients", json={"name": "Acme"})
    assert r.status_code == 403 and r.json()["detail"] == "Missing CSRF header"


def test_production_cookies_are_secure(monkeypatch):
    from app.config import Settings
    monkeypatch.setenv("ENVIRONMENT", "production")
    monkeypatch.setenv("SECRET_KEY", "p" * 48)
    monkeypatch.setenv("ENCRYPTION_KEY", Fernet.generate_key().decode())
    assert Settings(_env_file=None).cookie_secure is True


# ── Cross-tenant login ────────────────────────────────────────────────────────

def test_email_in_two_firms_gets_firm_picker(ctx):
    c = ctx["client"]
    a = make_firm(ctx, "Alpha Advocates", [("shared@law.ke", roles(ctx).associate)])
    b = make_firm(ctx, "Beta & Co", [("shared@law.ke", roles(ctx).paralegal)])
    r = login(c, "shared@law.ke")
    assert r.json()["status"] == "select_firm"
    assert {f["id"] for f in r.json()["firms"]} == {a["tenant_id"], b["tenant_id"]}
    assert "lexpro_access" not in c.cookies

    r = login(c, "shared@law.ke", tenant_id=b["tenant_id"])
    assert r.json()["status"] == "ok" and r.json()["tenant"]["name"] == "Beta & Co"
    assert c.get("/api/v1/auth/session").json()["user"]["id"] == b["shared@law.ke"]


def test_firm_picker_only_lists_firms_where_password_matches(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("shared@law.ke", roles(ctx).associate)])
    b = make_firm(ctx, "Beta", [("shared@law.ke", roles(ctx).associate)])

    async def change_pw():
        from app.auth.jwt import hash_password
        async with ctx["db"].AsyncSessionLocal() as s:
            u = await s.get(ctx["models"].User, b["shared@law.ke"])
            u.hashed_password = hash_password("Different-Pass-1")
            await s.commit()
    ctx["run"](change_pw)
    r = login(c, "shared@law.ke")
    assert r.json()["status"] == "ok" and r.json()["tenant"]["name"] == "Alpha"
    assert login(c, "shared@law.ke", tenant_id=b["tenant_id"]).status_code == 401


def test_tenant_isolation_after_login(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("a@alpha.ke", roles(ctx).associate)])
    make_firm(ctx, "Beta", [("b@beta.ke", roles(ctx).associate)])
    assert login(c, "b@beta.ke").status_code == 200
    assert c.post("/api/v1/clients", json={"name": "Beta Client"}, headers=CSRF).status_code in (200, 201)
    c.post("/api/v1/auth/logout", headers=CSRF)
    assert login(c, "a@alpha.ke").status_code == 200
    names = [cl["name"] for cl in c.get("/api/v1/clients").json()]
    assert "Beta Client" not in names


def test_login_email_is_case_insensitive(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("Mixed@Alpha.ke", roles(ctx).associate)])
    assert login(c, "mixed@alpha.ke").json()["status"] == "ok"


# ── Throttling ────────────────────────────────────────────────────────────────

def test_lockout_after_repeated_failures(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("assoc@alpha.co.ke", roles(ctx).associate)])
    for _ in range(5):
        assert login(c, "assoc@alpha.co.ke", password="wrong").status_code == 401
    r = login(c, "assoc@alpha.co.ke")
    assert r.status_code == 429 and int(r.headers["Retry-After"]) > 0


def test_success_resets_failure_count(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("assoc@alpha.co.ke", roles(ctx).associate)])
    for _ in range(4):
        login(c, "assoc@alpha.co.ke", password="wrong")
    assert login(c, "assoc@alpha.co.ke").status_code == 200
    for _ in range(4):
        assert login(c, "assoc@alpha.co.ke", password="wrong").status_code == 401
    assert login(c, "assoc@alpha.co.ke").status_code == 200


# ── Refresh and logout ────────────────────────────────────────────────────────

def test_refresh_rotates_and_reuse_revokes_family(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("assoc@alpha.co.ke", roles(ctx).associate)])
    login(c, "assoc@alpha.co.ke")
    old_refresh = c.cookies.get("lexpro_refresh")
    r = c.post("/api/v1/auth/refresh", headers=CSRF)
    assert r.status_code == 200
    new_refresh = c.cookies.get("lexpro_refresh")
    assert new_refresh and new_refresh != old_refresh

    # Push the old token's revocation outside the concurrent-tab grace period, then replay it.
    async def age():
        from sqlalchemy import update
        from app.auth.sessions import utcnow
        m = ctx["models"]
        async with ctx["db"].AsyncSessionLocal() as s:
            await s.execute(update(m.RefreshToken).where(m.RefreshToken.revoked_at.isnot(None))
                            .values(revoked_at=utcnow() - timedelta(minutes=5)))
            await s.commit()
    ctx["run"](age)
    access = c.cookies.get("lexpro_access")
    c.cookies.clear()
    c.cookies.set("lexpro_refresh", old_refresh, path="/api/v1/auth")
    assert c.post("/api/v1/auth/refresh", headers=CSRF).status_code == 401
    # The whole family is gone: the newer refresh token and the access token are dead too.
    c.cookies.clear()
    c.cookies.set("lexpro_refresh", new_refresh, path="/api/v1/auth")
    assert c.post("/api/v1/auth/refresh", headers=CSRF).status_code == 401
    c.cookies.set("lexpro_access", access, path="/api")
    assert c.get("/api/v1/clients").status_code == 401


def test_concurrent_refresh_within_grace_is_allowed(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("assoc@alpha.co.ke", roles(ctx).associate)])
    login(c, "assoc@alpha.co.ke")
    old_refresh = c.cookies.get("lexpro_refresh")
    assert c.post("/api/v1/auth/refresh", headers=CSRF).status_code == 200
    c.cookies.set("lexpro_refresh", old_refresh, path="/api/v1/auth")
    assert c.post("/api/v1/auth/refresh", headers=CSRF).status_code == 200


def test_logout_kills_access_token_immediately(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("assoc@alpha.co.ke", roles(ctx).associate)])
    login(c, "assoc@alpha.co.ke")
    access = c.cookies.get("lexpro_access")
    assert c.post("/api/v1/auth/logout", headers=CSRF).status_code == 204
    c.cookies.set("lexpro_access", access, path="/api")
    assert c.get("/api/v1/clients").status_code == 401
    assert c.post("/api/v1/auth/refresh", headers=CSRF).status_code == 401


def test_public_tenant_list_removed(ctx):
    assert ctx["client"].get("/api/v1/auth/tenants").status_code in (404, 405)


# ── Second factor ─────────────────────────────────────────────────────────────

def enrol(c):
    secret = c.post("/api/v1/auth/mfa/setup", headers=CSRF).json()["secret"]
    r = c.post("/api/v1/auth/mfa/enable", json={"code": totp_code(secret, -1)}, headers=CSRF)
    assert r.status_code == 200, r.text
    return secret, r.json()["recovery_codes"]


def test_partner_must_enrol_before_using_the_app(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("partner@alpha.ke", roles(ctx).partner)])
    r = login(c, "partner@alpha.ke")
    assert r.json()["mfa_setup_required"] is True
    r = c.get("/api/v1/clients")
    assert r.status_code == 403 and r.json()["detail"] == "mfa_setup_required"
    assert c.get("/api/v1/auth/session").json()["mfa_setup_required"] is True

    secret, codes = enrol(c)
    assert len(codes) == 10
    assert c.get("/api/v1/clients").status_code == 200
    assert c.get("/api/v1/auth/session").json()["mfa_setup_required"] is False


def test_enrolled_partner_cannot_log_in_without_second_factor(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("partner@alpha.ke", roles(ctx).partner)])
    login(c, "partner@alpha.ke")
    secret, codes = enrol(c)
    c.cookies.clear()

    r = login(c, "partner@alpha.ke")
    assert r.json() == {"status": "mfa_required"}
    assert "lexpro_access" not in c.cookies
    assert c.get("/api/v1/clients").status_code == 401
    assert c.post("/api/v1/auth/mfa/verify", json={"code": "000000"}, headers=CSRF).status_code == 401
    r = c.post("/api/v1/auth/mfa/verify", json={"code": totp_code(secret, 0)}, headers=CSRF)
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert c.get("/api/v1/clients").status_code == 200

    # Same code can't be replayed.
    c.cookies.clear()
    login(c, "partner@alpha.ke")
    assert c.post("/api/v1/auth/mfa/verify", json={"code": totp_code(secret, 0)}, headers=CSRF).status_code == 401


def test_recovery_code_works_once(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("partner@alpha.ke", roles(ctx).partner)])
    login(c, "partner@alpha.ke")
    _, codes = enrol(c)
    for expected in (200, 401):
        c.cookies.clear()
        login(c, "partner@alpha.ke")
        r = c.post("/api/v1/auth/mfa/verify", json={"code": codes[0].upper()}, headers=CSRF)
        assert r.status_code == expected
    assert r.status_code == 401


def test_second_factor_attempts_are_throttled(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("partner@alpha.ke", roles(ctx).partner)])
    login(c, "partner@alpha.ke")
    secret, _ = enrol(c)
    c.cookies.clear()
    login(c, "partner@alpha.ke")
    for _ in range(5):
        c.post("/api/v1/auth/mfa/verify", json={"code": "123456"}, headers=CSRF)
    r = c.post("/api/v1/auth/mfa/verify", json={"code": totp_code(secret, 0)}, headers=CSRF)
    assert r.status_code == 429


def test_enabling_mfa_ends_other_sessions(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("assoc@alpha.co.ke", roles(ctx).associate)])
    login(c, "assoc@alpha.co.ke")
    other_access = c.cookies.get("lexpro_access")
    c.cookies.clear()
    login(c, "assoc@alpha.co.ke")
    enrol(c)
    assert c.get("/api/v1/clients").status_code == 200
    c.cookies.clear()
    c.cookies.set("lexpro_access", other_access, path="/api")
    assert c.get("/api/v1/clients").status_code == 401


def test_associate_can_work_without_mfa_and_can_turn_it_off(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("assoc@alpha.co.ke", roles(ctx).associate)])
    assert login(c, "assoc@alpha.co.ke").json()["mfa_setup_required"] is False
    secret, _ = enrol(c)
    r = c.post("/api/v1/auth/mfa/disable", json={"password": PASSWORD, "code": totp_code(secret, 0)}, headers=CSRF)
    assert r.status_code == 204
    assert c.get("/api/v1/auth/mfa").json()["enabled"] is False


def test_partner_cannot_turn_mfa_off(ctx):
    c = ctx["client"]
    make_firm(ctx, "Alpha", [("partner@alpha.ke", roles(ctx).partner)])
    login(c, "partner@alpha.ke")
    secret, _ = enrol(c)
    r = c.post("/api/v1/auth/mfa/disable", json={"password": PASSWORD, "code": totp_code(secret, 0)}, headers=CSRF)
    assert r.status_code == 403


def test_admin_can_reset_colleague_mfa_only_in_own_firm(ctx):
    c = ctx["client"]
    a = make_firm(ctx, "Alpha", [("admin@alpha.ke", roles(ctx).admin), ("partner@alpha.ke", roles(ctx).partner)])
    b = make_firm(ctx, "Beta", [("partner@beta.ke", roles(ctx).partner)])
    login(c, "partner@alpha.ke")
    enrol(c)
    c.cookies.clear()

    login(c, "admin@alpha.ke")
    enrol(c)
    assert c.post(f"/api/v1/auth/mfa/reset/{b['partner@beta.ke']}", headers=CSRF).status_code == 404
    assert c.post(f"/api/v1/auth/mfa/reset/{a['partner@alpha.ke']}", headers=CSRF).status_code == 204
    c.cookies.clear()
    r = login(c, "partner@alpha.ke")
    assert r.json()["status"] == "ok" and r.json()["mfa_setup_required"] is True


def test_non_admin_cannot_reset_mfa(ctx):
    c = ctx["client"]
    a = make_firm(ctx, "Alpha", [("assoc@alpha.co.ke", roles(ctx).associate), ("p@alpha.ke", roles(ctx).partner)])
    login(c, "assoc@alpha.co.ke")
    assert c.post(f"/api/v1/auth/mfa/reset/{a['p@alpha.ke']}", headers=CSRF).status_code == 403
