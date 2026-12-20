"""Firm A can never read, change, delete or link to firm B's data, on any router (issue #6)."""
import pytest
from dbkit import CSRF, ctx, env, two_firms  # noqa: F401

SECRET_STRINGS = ["Beta Secret Client", "Beta Secret Matter", "beta-secret.pdf", "Beta hearing", "Beta work", "BETA-1"]


def by_id(b):
    """(method, path, body) for every route that takes one of firm B's ids."""
    return [
        ("get", f"/api/v1/clients/{b['client']}", None),
        ("put", f"/api/v1/clients/{b['client']}", {"name": "pwned"}),
        ("delete", f"/api/v1/clients/{b['client']}", None),
        ("get", f"/api/v1/cases/{b['case']}", None),
        ("put", f"/api/v1/cases/{b['case']}", {"title": "pwned"}),
        ("delete", f"/api/v1/cases/{b['case']}", None),
        ("get", f"/api/v1/billing/{b['invoice']}", None),
        ("put", f"/api/v1/billing/{b['invoice']}", {"notes": "pwned"}),
        ("get", f"/api/v1/billing/{b['invoice']}/pdf", None),
        ("post", f"/api/v1/billing/{b['invoice']}/void", {"reason": "pwned"}),
        ("post", f"/api/v1/billing/{b['invoice']}/payments", {"amount": 1, "method": "Cash"}),
        ("get", f"/api/v1/documents/{b['document']}/download", None),
        ("delete", f"/api/v1/documents/{b['document']}", None),
        ("put", f"/api/v1/calendar/{b['event']}", {"title": "pwned"}),
        ("delete", f"/api/v1/calendar/{b['event']}", None),
        ("put", f"/api/v1/time/{b['time']}", {"hours": 99}),
        ("delete", f"/api/v1/time/{b['time']}", None),
        ("put", f"/api/v1/staff/{b['assoc']}", {"name": "pwned"}),
        ("put", f"/api/v1/staff/{b['admin']}/set-default-admin", None),
        ("delete", f"/api/v1/staff/{b['assoc']}", None),
        ("post", f"/api/v1/auth/mfa/reset/{b['assoc']}", None),
        ("get", f"/api/v1/kyc/{b['client']}", None),
        ("put", f"/api/v1/kyc/{b['client']}", {"id_type": "pwned"}),
        ("post", f"/api/v1/kyc/{b['client']}/verify", None),
        ("post", f"/api/v1/kyc/{b['client']}/reject", None),
    ]


def test_cannot_touch_other_firms_records_by_id(ctx):
    firms = two_firms(ctx)
    c = ctx["client"]
    for method, path, body in by_id(firms["b"]):
        kwargs = {"headers": CSRF}
        if body is not None:
            kwargs["json"] = body
        r = getattr(c, method)(path, **kwargs)
        assert r.status_code == 404, f"{method.upper()} {path} -> {r.status_code} {r.text[:200]}"


def test_other_firms_records_are_unchanged(ctx):
    firms = two_firms(ctx)
    c = ctx["client"]
    for method, path, body in by_id(firms["b"]):
        getattr(c, method)(path, headers=CSRF, **({"json": body} if body is not None else {}))
    from dbkit import sign_in
    sign_in(c, "admin@beta.ke")
    b = firms["b"]
    assert c.get(f"/api/v1/clients/{b['client']}").json()["name"] == "Beta Secret Client"
    assert c.get(f"/api/v1/cases/{b['case']}").json()["title"] == "Beta Secret Matter"
    assert c.get(f"/api/v1/kyc/{b['client']}").json()["status"] == "Pending"
    assert {s["name"] for s in c.get("/api/v1/staff").json()} == {"admin", "assoc"}
    assert len(c.get("/api/v1/time").json()) == 1


@pytest.mark.parametrize("path", [
    "/api/v1/clients", "/api/v1/cases", "/api/v1/billing", "/api/v1/documents", "/api/v1/calendar",
    "/api/v1/time", "/api/v1/staff", "/api/v1/audit", "/api/v1/billing/summary", "/api/v1/audit/export.csv", "/api/v1/dashboard/stats",
    "/api/v1/settings", "/api/v1/auth/session",
])
def test_lists_and_reports_never_include_other_firm(ctx, path):
    two_firms(ctx)
    r = ctx["client"].get(path)
    assert r.status_code == 200, r.text
    for secret in SECRET_STRINGS:
        assert secret not in r.text, f"{path} leaked {secret!r}"


def test_filters_by_other_firms_ids_return_nothing(ctx):
    firms = two_firms(ctx)
    c, b = ctx["client"], firms["b"]
    assert c.get("/api/v1/cases", params={"client_id": b["client"]}).json() == []
    assert c.get("/api/v1/billing", params={"client_id": b["client"]}).json() == []
    assert c.get("/api/v1/documents", params={"case_id": b["case"]}).json() == []
    assert c.get("/api/v1/time", params={"case_id": b["case"], "user_id": b["admin"]}).json() == []
    assert c.get("/api/v1/audit", params={"entity_id": b["client"]}).json() == []


def test_cannot_link_own_records_to_other_firms_records(ctx):
    """Linking would leak names through joins, e.g. a matter showing firm B's client name."""
    firms = two_firms(ctx)
    c, b = ctx["client"], firms["b"]
    attempts = [
        ("post", "/api/v1/cases", {"title": "Mine", "client_id": b["client"]}),
        ("post", "/api/v1/cases", {"title": "Mine", "assigned_user_id": b["assoc"]}),
        ("post", "/api/v1/billing", {"number": "A-1", "client_id": b["client"],
                                     "items": [{"description": "x", "hours": 1, "rate": 1}]}),
        ("post", "/api/v1/billing", {"number": "A-2", "items": [{"description": "x", "hours": 1, "rate": 1,
                                                                 "case_id": b["case"]}]}),
        ("post", "/api/v1/documents", {"name": "x.pdf", "case_id": b["case"]}),
        ("post", "/api/v1/calendar", {"title": "x", "date": "2027-01-01T09:00:00", "case_id": b["case"]}),
        ("post", "/api/v1/calendar", {"title": "x", "date": "2027-01-01T09:00:00", "lawyer_id": b["assoc"]}),
        ("post", "/api/v1/time", {"hours": 1, "rate": 1, "case_id": b["case"]}),
    ]
    for method, path, body in attempts:
        r = getattr(c, method)(path, json=body, headers=CSRF)
        assert r.status_code == 404, f"{path} {body} -> {r.status_code} {r.text[:200]}"
    r = c.post("/api/v1/documents/upload", files={"file": ("x.txt", b"x", "text/plain")},
               data={"case_id": b["case"]}, headers=CSRF)
    assert r.status_code == 404

    mine = c.post("/api/v1/cases", json={"title": "Mine"}, headers=CSRF).json()["id"]
    assert c.put(f"/api/v1/cases/{mine}", json={"client_id": b["client"]}, headers=CSRF).status_code == 404
    ev = c.post("/api/v1/calendar", json={"title": "Mine", "date": "2027-01-01T09:00:00"}, headers=CSRF).json()["id"]
    assert c.put(f"/api/v1/calendar/{ev}", json={"case_id": b["case"]}, headers=CSRF).status_code == 404
