"""Role-based access control (issue #3): every write route refuses roles that lack its permission."""
import uuid
from pathlib import Path

import pytest
from dbkit import CSRF, PASSWORD, ctx, env, make_firm, sign_in  # noqa: F401

X = str(uuid.uuid4())  # any id: the permission check runs before the record is looked up

# (method, path, json body, permission)
WRITE_ROUTES = [
    ("post", "/api/v1/clients", {"name": "A"}, "clients.create"),
    ("put", f"/api/v1/clients/{X}", {"name": "A"}, "clients.edit"),
    ("delete", f"/api/v1/clients/{X}", None, "clients.delete"),
    ("post", "/api/v1/cases", {"title": "A"}, "cases.create"),
    ("put", f"/api/v1/cases/{X}", {"title": "A"}, "cases.edit"),
    ("delete", f"/api/v1/cases/{X}", None, "cases.delete"),
    ("post", "/api/v1/cases/conflict-check", {"name": "A"}, "conflicts.check"),
    ("post", "/api/v1/billing", {"amount": 1}, "billing.create"),
    ("put", f"/api/v1/billing/{X}", {"notes": "x"}, "billing.edit"),
    ("post", f"/api/v1/billing/{X}/void", {"reason": "duplicate"}, "billing.edit"),
    ("post", f"/api/v1/billing/{X}/payments", {"amount": 1, "method": "Cash"}, "billing.edit"),
    ("delete", f"/api/v1/billing/{X}/payments/{X}", None, "billing.edit"),
    ("post", "/api/v1/documents", {"name": "A"}, "documents.upload"),
    ("post", "/api/v1/documents/upload", None, "documents.upload"),
    ("delete", f"/api/v1/documents/{X}", None, "documents.delete"),
    ("post", "/api/v1/calendar", {"title": "A"}, "calendar.edit"),
    ("put", f"/api/v1/calendar/{X}", {"title": "A"}, "calendar.edit"),
    ("delete", f"/api/v1/calendar/{X}", None, "calendar.edit"),
    ("post", "/api/v1/staff", {"name": "A", "email": "a@b.c", "password": "x"}, "staff.manage"),
    ("put", f"/api/v1/staff/{X}", {"name": "A"}, "staff.manage"),
    ("put", f"/api/v1/staff/{X}/set-default-admin", None, "staff.manage"),
    ("delete", f"/api/v1/staff/{X}", None, "staff.manage"),
    ("post", "/api/v1/time", {"hours": 1}, "time.record"),
    ("put", f"/api/v1/time/{X}", {"hours": 1}, "time.record"),
    ("delete", f"/api/v1/time/{X}", None, "time.record"),
    ("put", "/api/v1/settings/profile", {"name": "A"}, "settings.manage"),
    ("put", "/api/v1/settings/storage", {"provider": "lexpro_managed"}, "settings.manage"),
    ("post", "/api/v1/settings/storage/verify", None, "settings.manage"),
    ("put", f"/api/v1/kyc/{X}", {}, "kyc.edit"),
    ("post", f"/api/v1/kyc/{X}/verify", None, "kyc.approve"),
    ("post", f"/api/v1/kyc/{X}/reject", None, "kyc.approve"),
    ("delete", "/api/v1/gcal/disconnect", None, "settings.manage"),
    ("post", "/api/v1/gcal/sync", None, "calendar.edit"),
    ("post", f"/api/v1/auth/mfa/reset/{X}", None, "staff.manage"),
]

ROLE_NAMES = ["admin", "senior_partner", "partner", "associate", "junior_associate", "paralegal", "accounts", "compliance"]


def test_every_write_route_is_covered(ctx):
    """New write routes must be added to WRITE_ROUTES (and so get a permission)."""
    app = ctx["app"]
    declared = {(m, p.split("?")[0]) for m, p, _, _ in WRITE_ROUTES}
    public = {"/api/v1/onboarding/verify-storage", "/api/v1/onboarding/register", "/api/v1/admin"}
    missing = []
    for route in app.routes:
        for method in getattr(route, "methods", set()) - {"GET", "HEAD", "OPTIONS"}:
            path = route.path
            if path.startswith("/api/v1/auth") and "/mfa/reset" not in path:
                continue  # sign-in and own-account endpoints
            if any(path.startswith(p) for p in public):
                continue
            concrete = path.replace("{client_id}", X).replace("{case_id}", X).replace("{invoice_id}", X) \
                .replace("{doc_id}", X).replace("{payment_id}", X).replace("{event_id}", X).replace("{user_id}", X).replace("{entry_id}", X)
            if (method.lower(), concrete) not in declared:
                missing.append(f"{method} {path}")
    assert not missing, f"Write routes without a permission test: {missing}"


@pytest.mark.parametrize("role_name", ROLE_NAMES)
def test_roles_get_403_on_write_routes_they_lack(ctx, role_name):
    from app.auth.permissions import permissions_for
    role = ctx["models"].UserRole[role_name]
    granted = {p.value for p in permissions_for(role)}
    make_firm(ctx, "Firm", [(f"{role_name}@firm.ke", role)])
    c = ctx["client"]
    session = sign_in(c, f"{role_name}@firm.ke")
    assert set(session["permissions"]) == granted

    checked = 0
    for method, path, body, perm in WRITE_ROUTES:
        if perm in granted:
            continue
        kwargs = {"headers": CSRF}
        if body is not None:
            kwargs["json"] = body
        r = getattr(c, method)(path, **kwargs)
        assert r.status_code == 403, f"{role.value} {method.upper()} {path}: {r.status_code} {r.text}"
        checked += 1
    if role_name != "admin":
        assert checked > 0


def test_paralegal_limits(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("para@firm.ke", m.UserRole.paralegal)])
    c = ctx["client"]
    sign_in(c, "para@firm.ke")
    r = c.post("/api/v1/clients", json={"name": "Wanjiku Holdings"}, headers=CSRF)
    assert r.status_code == 201
    cid = r.json()["id"]
    assert c.delete(f"/api/v1/clients/{cid}", headers=CSRF).status_code == 403
    assert c.get("/api/v1/billing").status_code == 403
    assert c.put(f"/api/v1/billing/{X}", json={"notes": "x"}, headers=CSRF).status_code == 403
    assert c.post(f"/api/v1/billing/{X}/payments", json={"amount": 1, "method": "Cash"}, headers=CSRF).status_code == 403
    assert c.put("/api/v1/settings/profile", json={"name": "Hacked"}, headers=CSRF).status_code == 403
    stats = c.get("/api/v1/dashboard/stats").json()
    assert stats["total_revenue"] == 0 and stats["total_billed"] == 0


def test_own_time_only_for_fee_earners(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("a1@firm.ke", m.UserRole.associate), ("a2@firm.ke", m.UserRole.associate),
                            ("p@firm.ke", m.UserRole.partner)])
    c = ctx["client"]
    sign_in(c, "a1@firm.ke")
    e1 = c.post("/api/v1/time", json={"description": "Drafting", "hours": 2, "rate": 10000}, headers=CSRF)
    assert e1.status_code == 201, e1.text
    e1 = e1.json()["id"]
    sign_in(c, "a2@firm.ke")
    c.post("/api/v1/time", json={"description": "Research", "hours": 1, "rate": 10000}, headers=CSRF)
    assert [e["description"] for e in c.get("/api/v1/time").json()] == ["Research"]
    assert c.put(f"/api/v1/time/{e1}", json={"hours": 9}, headers=CSRF).status_code == 403
    assert c.delete(f"/api/v1/time/{e1}", headers=CSRF).status_code == 403

    sign_in(c, "p@firm.ke")
    assert len(c.get("/api/v1/time").json()) == 2
    assert c.put(f"/api/v1/time/{e1}", json={"hours": 3}, headers=CSRF).status_code == 200


def test_back_office_roles(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("acc@firm.ke", m.UserRole.accounts), ("comp@firm.ke", m.UserRole.compliance),
                            ("assoc@firm.ke", m.UserRole.associate)])
    c = ctx["client"]
    sign_in(c, "assoc@firm.ke")
    cid = c.post("/api/v1/clients", json={"name": "Client"}, headers=CSRF).json()["id"]
    assert c.post(f"/api/v1/kyc/{cid}/verify", headers=CSRF).status_code == 403

    sign_in(c, "comp@firm.ke")
    assert c.post(f"/api/v1/kyc/{cid}/verify", headers=CSRF).json()["status"] == "Verified"
    assert c.get("/api/v1/time").status_code == 403
    assert c.post("/api/v1/clients", json={"name": "X"}, headers=CSRF).status_code == 403

    sign_in(c, "acc@firm.ke")
    assert c.get("/api/v1/billing").status_code == 200
    assert c.get("/api/v1/time").status_code == 200
    assert c.post("/api/v1/clients", json={"name": "X"}, headers=CSRF).status_code == 403


def test_staff_management_guards(ctx):
    m = ctx["models"]
    f = make_firm(ctx, "Firm", [("admin@firm.ke", m.UserRole.admin), ("assoc@firm.ke", m.UserRole.associate)])
    c = ctx["client"]
    sign_in(c, "assoc@firm.ke")
    new_admin = {"name": "Mallory", "email": "m@firm.ke", "password": "Pass-1234", "role": "Admin"}
    assert c.post("/api/v1/staff", json=new_admin, headers=CSRF).status_code == 403
    assert c.put(f"/api/v1/staff/{f['assoc@firm.ke']}", json={"role": "Admin"}, headers=CSRF).status_code == 403

    sign_in(c, "admin@firm.ke")
    r = c.post("/api/v1/staff", json={"name": "Akinyi", "email": "ak@firm.ke", "password": PASSWORD,
                                       "role": "Accounts"}, headers=CSRF)
    assert r.status_code == 201 and r.json()["role"] == "Accounts"
    assert "billing.edit" in r.json()["permissions"]
    assert c.post("/api/v1/staff", json={**new_admin, "role": "Overlord"}, headers=CSRF).status_code == 422
    r = c.put(f"/api/v1/staff/{f['admin@firm.ke']}", json={"role": "Partner"}, headers=CSRF)
    assert r.status_code == 400  # can't demote the only admin
    # The new Accounts user can sign in (the 'accounts' enum value exists in the database).
    assert sign_in(c, "ak@firm.ke")["user"]["role"] == "Accounts"


def test_permissions_doc_is_up_to_date(ctx):
    from app.auth.permissions import render_markdown
    doc = Path(__file__).resolve().parents[2] / "docs" / "permissions.md"
    assert doc.read_text(encoding="utf-8") == render_markdown(), \
        "Run: cd backend && python -m app.scripts.render_permissions"
