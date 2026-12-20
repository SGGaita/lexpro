"""Firm sign-up: creates firm + admin, signs them in, sends them to two-step setup."""
from dbkit import CSRF, ctx, env  # noqa: F401

FIRM = {
    "firm": {"name": "Kamau & Associates", "location": "Nairobi, Kenya", "plan": "Professional"},
    "admin": {"name": "Grace Kamau", "email": "grace@kamau.co.ke", "password": "Strong-Pass-2027"},
    "storage": {"provider": "lexpro_managed"},
}


def test_register_firm_signs_admin_in_and_requires_two_step(ctx):
    c = ctx["client"]
    c.cookies.clear()
    r = c.post("/api/v1/onboarding/register", json=FIRM, headers=CSRF)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["tenant"]["name"] == "Kamau & Associates"
    assert body["user"]["role"] == "Admin" and body["mfa_setup_required"] is True
    assert "access_token" not in body and "lexpro_access" in c.cookies
    # Signed in, but the app is locked until two-step verification is set up.
    assert c.get("/api/v1/auth/session").json()["user"]["email"] == "grace@kamau.co.ke"
    assert c.get("/api/v1/clients").json()["detail"] == "mfa_setup_required"


def test_register_rejects_duplicate_email_any_case_and_needs_csrf(ctx):
    c = ctx["client"]
    c.cookies.clear()
    assert c.post("/api/v1/onboarding/register", json=FIRM).status_code == 403
    assert c.post("/api/v1/onboarding/register", json=FIRM, headers=CSRF).status_code == 201
    dup = {**FIRM, "firm": {**FIRM["firm"], "name": "Other"},
           "admin": {**FIRM["admin"], "email": "GRACE@kamau.co.ke"}}
    c.cookies.clear()
    r = c.post("/api/v1/onboarding/register", json=dup, headers=CSRF)
    assert r.status_code == 400 and "already exists" in r.json()["detail"]


def test_register_is_audited(ctx):
    c = ctx["client"]
    c.cookies.clear()
    tenant_id = c.post("/api/v1/onboarding/register", json=FIRM, headers=CSRF).json()["tenant"]["id"]

    async def count():
        from sqlalchemy import text
        async with ctx["db"].engine.connect() as conn:
            return (await conn.execute(text(
                "SELECT entity_type FROM audit_events WHERE tenant_id = :t ORDER BY entity_type"), {"t": tenant_id})).scalars().all()
    assert ctx["run"](count) == ["firm", "staff"]
