"""Request IDs, JSON logs, Sentry scrubbing and readiness (issue #8)."""
import json
import logging

from dbkit import CSRF, ctx, env, make_firm, sign_in  # noqa: F401


def test_request_id_is_generated_echoed_and_sanitised(ctx):
    c = ctx["client"]
    r = c.get("/api/health")
    assert len(r.headers["X-Request-ID"]) == 32
    assert c.get("/api/health", headers={"X-Request-ID": "trace-abc-12345"}).headers["X-Request-ID"] == "trace-abc-12345"
    bad = c.get("/api/health", headers={"X-Request-ID": "x\"><script>"}).headers["X-Request-ID"]
    assert bad != "x\"><script>" and len(bad) == 32
    # Vercel's id is used when the caller sends none.
    assert c.get("/api/health", headers={"x-vercel-id": "fra1::abcd1234-5678"}).headers["X-Request-ID"] == "fra1::abcd1234-5678"


def test_access_log_has_request_context_without_query_or_secrets(ctx, caplog):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("a@firm.ke", m.UserRole.associate)])
    c = ctx["client"]
    sign_in(c, "a@firm.ke")
    caplog.set_level(logging.INFO, logger="lexpro.request")
    c.get("/api/v1/clients?search=Confidential+Client", headers={"X-Request-ID": "req-test-000001"})
    rec = next(r for r in caplog.records if r.name == "lexpro.request" and r.path == "/api/v1/clients")
    assert (rec.method, rec.status, rec.user_id is not None, rec.tenant_id is not None) == ("GET", 200, True, True)
    from app.observability import JsonFormatter, request_id_var
    token = request_id_var.set("req-test-000001")
    try:
        line = json.loads(JsonFormatter().format(rec))
    finally:
        request_id_var.reset(token)
    assert line["request_id"] == "req-test-000001" and line["status"] == 200 and line["level"] == "info"
    assert "Confidential" not in json.dumps(line)


def test_failed_logins_are_logged_at_info_not_as_errors(ctx, caplog):
    caplog.set_level(logging.INFO, logger="lexpro.request")
    ctx["client"].post("/api/v1/auth/login", json={"email": "x@y.z", "password": "nope"}, headers=CSRF)
    rec = next(r for r in caplog.records if getattr(r, "path", "") == "/api/v1/auth/login")
    assert rec.status == 401 and rec.levelno == logging.INFO


def test_sentry_events_are_scrubbed():
    from app.observability import _before_send
    event = {
        "request": {"url": "https://x/api/v1/clients", "query_string": "search=Wanjiru",
                    "cookies": {"lexpro_access": "secret"}, "data": {"name": "Wanjiru Holdings"},
                    "headers": {"Cookie": "lexpro_access=secret", "Authorization": "Bearer t",
                                "User-Agent": "Chrome", "X-LexPro-CSRF": "1"}},
        "user": {"id": "u1", "email": "grace@kamau.co.ke", "ip_address": "197.0.0.1"},
    }
    out = _before_send(event, {})
    dumped = json.dumps(out)
    for secret in ("secret", "Wanjiru", "Bearer", "grace@", "197.0.0.1"):
        assert secret not in dumped
    assert out["request"]["headers"] == {"User-Agent": "Chrome"} and out["user"] == {"id": "u1"}


def test_readiness_checks_database_and_schema(ctx):
    r = ctx["client"].get("/api/health/ready")
    assert r.status_code == 200, r.text
    body = r.json()
    from app.migrate import head_revision
    assert body["status"] == "ready" and body["database"] == "up" and body["schema"] == head_revision()


def test_api_security_headers(ctx):
    r = ctx["client"].get("/api/health")
    h = r.headers
    assert h["X-Content-Type-Options"] == "nosniff" and h["X-Frame-Options"] == "DENY"
    assert h["Cache-Control"] == "no-store"
    assert "frame-ancestors 'none'" in h["Content-Security-Policy"]
    assert h["Referrer-Policy"] == "strict-origin-when-cross-origin"


def test_passwords_need_ten_characters(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("admin@firm.ke", m.UserRole.admin)])
    c = ctx["client"]
    sign_in(c, "admin@firm.ke")
    short = c.post("/api/v1/staff", json={"name": "A", "email": "a@firm.ke", "password": "short123"}, headers=CSRF)
    assert short.status_code == 422
    ok = c.post("/api/v1/staff", json={"name": "A", "email": "a@firm.ke", "password": "long-enough-1"}, headers=CSRF)
    assert ok.status_code == 201
