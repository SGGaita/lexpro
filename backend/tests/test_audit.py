"""Audit log (issue #5): every client-data write is recorded, scoped to the firm, and read-only."""
import csv
import io

import pytest
from dbkit import CSRF, ctx, env, make_firm, sign_in  # noqa: F401
from sqlalchemy import text


def events(c, **params):
    r = c.get("/api/v1/audit", params={"limit": 500, **params})
    assert r.status_code == 200, r.text
    return r.json()


def test_every_client_data_write_is_audited(ctx):
    m = ctx["models"]
    f = make_firm(ctx, "Firm", [("admin@firm.ke", m.UserRole.admin)])
    c = ctx["client"]
    sign_in(c, "admin@firm.ke")
    admin_id = f["admin@firm.ke"]

    cl = c.post("/api/v1/clients", json={"name": "Wanjiru Ltd", "email": "w@x.ke"}, headers=CSRF).json()["id"]
    c.put(f"/api/v1/clients/{cl}", json={"email": "info@wanjiru.ke"}, headers=CSRF)
    case = c.post("/api/v1/cases", json={"title": "Wanjiru v. KRA", "client_id": cl, "fee": 150000}, headers=CSRF).json()["id"]
    c.put(f"/api/v1/cases/{case}", json={"status": "Pending"}, headers=CSRF)
    inv = c.post("/api/v1/billing", json={"number": "FN-1", "client_id": cl,
                                          "items": [{"description": "Advice", "hours": 2, "rate": 10000}]},
                 headers=CSRF).json()["id"]   # 20,000 + 16% VAT = 23,200
    c.post(f"/api/v1/billing/{inv}/payments", json={"amount": 20000, "method": "M-Pesa", "reference": "QX12AB"},
           headers=CSRF)
    doc = c.post("/api/v1/documents", json={"name": "Plaint.pdf", "case_id": case}, headers=CSRF).json()["id"]
    ev = c.post("/api/v1/calendar", json={"title": "Mention", "date": "2027-03-01T09:00:00", "case_id": case},
                headers=CSRF).json()["id"]
    c.put(f"/api/v1/calendar/{ev}", json={"title": "Mention (adjourned)"}, headers=CSRF)
    te = c.post("/api/v1/time", json={"hours": 1, "rate": 10000, "case_id": case, "description": "Research"},
                headers=CSRF).json()["id"]
    c.put(f"/api/v1/time/{te}", json={"hours": 1.5}, headers=CSRF)
    c.put(f"/api/v1/kyc/{cl}", json={"client_id": cl, "id_type": "Certificate of Incorporation",
                                     "id_number": "PVT-123"}, headers=CSRF)
    c.post(f"/api/v1/kyc/{cl}/verify", headers=CSRF)
    c.delete(f"/api/v1/time/{te}", headers=CSRF)
    c.delete(f"/api/v1/calendar/{ev}", headers=CSRF)
    c.delete(f"/api/v1/documents/{doc}", headers=CSRF)
    c.delete(f"/api/v1/cases/{case}", headers=CSRF)
    c.delete(f"/api/v1/clients/{cl}", headers=CSRF)

    seen = {(e["entity_type"], e["action"]) for e in events(c)}
    for entity in ("client", "case", "event", "time_entry"):
        for action in ("create", "update", "delete"):
            assert (entity, action) in seen, f"missing {entity} {action}; saw {sorted(seen)}"
    for expected in [("invoice", "create"), ("invoice", "update"), ("invoice_item", "create"), ("payment", "create"),
                     ("document", "create"), ("document", "delete"), ("kyc", "create"), ("kyc", "update")]:
        assert expected in seen, expected

    # Field-level diff, actor and request details.
    upd = events(c, entity_type="client", action="update")[0]
    assert upd["changes"] == {"email": ["w@x.ke", "info@wanjiru.ke"]}
    assert upd["user_id"] == admin_id and upd["user_name"] == "admin"
    assert upd["ip_address"] and upd["user_agent"]
    paid = events(c, entity_type="invoice", action="update")[0]["changes"]
    assert paid["paid"] == ["0.00", "20000.00"] and paid["status"] == ["Pending", "Partial"]
    created = events(c, entity_type="case", action="create")[0]
    assert created["entity_label"] == "Wanjiru v. KRA" and created["changes"]["fee"] == "150000.00"


def test_staff_changes_are_audited_without_secrets(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("admin@firm.ke", m.UserRole.admin)])
    c = ctx["client"]
    sign_in(c, "admin@firm.ke")
    r = c.post("/api/v1/staff", json={"name": "Otieno", "email": "o@firm.ke", "password": "Very-Secret-1"},
               headers=CSRF)
    new = events(c, entity_type="staff", action="create")[0]
    assert new["entity_id"] == r.json()["id"]
    assert new["changes"]["hashed_password"] == "•••"
    assert "Very-Secret-1" not in str(new) and "$2b$" not in str(new)


def test_document_download_is_audited(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("admin@firm.ke", m.UserRole.admin)])
    c = ctx["client"]
    sign_in(c, "admin@firm.ke")
    r = c.post("/api/v1/documents/upload", files={"file": ("brief.txt", b"privileged", "text/plain")},
               data={"type": "Report"}, headers=CSRF)
    assert r.status_code == 201, r.text
    doc = r.json()["id"]
    assert r.json()["type"] == "Report"
    assert c.get(f"/api/v1/documents/{doc}/download").status_code == 200
    dl = events(c, action="download")
    assert len(dl) == 1 and dl[0]["entity_id"] == doc and dl[0]["entity_label"] == "brief.txt"


def test_audit_is_tenant_scoped(ctx):
    m = ctx["models"]
    make_firm(ctx, "Alpha", [("admin@alpha.ke", m.UserRole.admin)])
    make_firm(ctx, "Beta", [("admin@beta.ke", m.UserRole.admin)])
    c = ctx["client"]
    sign_in(c, "admin@beta.ke")
    beta_client = c.post("/api/v1/clients", json={"name": "Beta secret client"}, headers=CSRF).json()["id"]
    sign_in(c, "admin@alpha.ke")
    c.post("/api/v1/clients", json={"name": "Alpha client"}, headers=CSRF)
    labels = [e["entity_label"] for e in events(c)]
    assert "Alpha client" in labels and "Beta secret client" not in labels
    assert events(c, entity_id=beta_client) == []
    assert "Beta secret client" not in c.get("/api/v1/audit/export.csv").text


def test_audit_log_is_read_only(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("admin@firm.ke", m.UserRole.admin)])
    c = ctx["client"]
    sign_in(c, "admin@firm.ke")
    c.post("/api/v1/clients", json={"name": "X"}, headers=CSRF)
    eid = events(c)[0]["id"]
    # No write routes exist...
    for method in ("put", "patch", "delete"):
        assert getattr(c, method)(f"/api/v1/audit/{eid}", headers=CSRF).status_code in (404, 405)
    assert c.post("/api/v1/audit", json={}, headers=CSRF).status_code == 405

    # ...and the database itself refuses edits and deletes.
    async def tamper(sql):
        async with ctx["db"].engine.begin() as conn:
            await conn.execute(text(sql), {"id": eid})
    for sql in ("UPDATE audit_events SET action = 'view' WHERE id = :id",
                "DELETE FROM audit_events WHERE id = :id"):
        with pytest.raises(Exception, match="append-only"):
            ctx["run"](tamper, sql)


def test_only_audit_roles_can_read(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("comp@firm.ke", m.UserRole.compliance), ("p@firm.ke", m.UserRole.partner),
                            ("assoc@firm.ke", m.UserRole.associate)])
    c = ctx["client"]
    for who in ("p@firm.ke", "assoc@firm.ke"):
        sign_in(c, who)
        assert c.get("/api/v1/audit").status_code == 403
        assert c.get("/api/v1/audit/export.csv").status_code == 403
    sign_in(c, "comp@firm.ke")
    assert c.get("/api/v1/audit").status_code == 200


def test_filters_and_csv_export(ctx):
    m = ctx["models"]
    f = make_firm(ctx, "Firm", [("admin@firm.ke", m.UserRole.admin), ("assoc@firm.ke", m.UserRole.associate)])
    c = ctx["client"]
    sign_in(c, "assoc@firm.ke")
    c.post("/api/v1/clients", json={"name": "=HYPERLINK(\"http://evil\")"}, headers=CSRF)
    sign_in(c, "admin@firm.ke")
    c.post("/api/v1/clients", json={"name": "Admin client"}, headers=CSRF)

    by_assoc = events(c, user_id=f["assoc@firm.ke"])
    assert {e["user_name"] for e in by_assoc} == {"assoc"}
    assert events(c, date_from="2000-01-01", date_to="2000-01-02") == []
    assert len(events(c, entity_type="client", action="create")) == 2
    assert c.get("/api/v1/audit", params={"action": "hack"}).status_code == 422

    r = c.get("/api/v1/audit/export.csv", params={"entity_type": "client"})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = list(csv.DictReader(io.StringIO(r.text)))
    assert len(rows) == 2
    assert {row["entity"] for row in rows} == {"Admin client", "'=HYPERLINK(\"http://evil\")"}
