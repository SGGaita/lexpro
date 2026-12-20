"""Fee notes (issue #7): create → part-pay → pay → void → print, with derived statuses."""
from datetime import datetime, timedelta

from dbkit import CSRF, ctx, env, make_firm, sign_in  # noqa: F401

LINES = [{"description": "Drafting plaint", "hours": 3, "rate": 15000},
         {"description": "Court filing fees (disbursement)", "hours": 1, "rate": 5000}]   # 50,000


def setup(ctx, role="partner"):
    m = ctx["models"]
    make_firm(ctx, "Kamau & Associates", [("acc@firm.ke", getattr(m.UserRole, role))])
    c = ctx["client"]
    sign_in(c, "acc@firm.ke")
    client = c.post("/api/v1/clients", json={"name": "Wanjiru Holdings"}, headers=CSRF)
    return c, client.json().get("id")


def new_note(c, client_id=None, **extra):
    r = c.post("/api/v1/billing", json={"client_id": client_id, "items": LINES, **extra}, headers=CSRF)
    assert r.status_code == 201, r.text
    return r.json()


def pay(c, note, amount, **extra):
    return c.post(f"/api/v1/billing/{note['id']}/payments",
                  json={"amount": amount, "method": "M-Pesa", "reference": "QK7H2X9P", **extra}, headers=CSRF)


def test_create_computes_totals_vat_and_number(ctx):
    c, client = setup(ctx, "partner")
    note = new_note(c, client)
    year = datetime.utcnow().year
    assert note["number"] == f"FN-{year}-0001"
    assert (note["subtotal"], note["vat_rate"], note["vat_amount"], note["amount"]) == (50000, 16, 8000, 58000)
    assert note["status"] == "Pending" and note["balance"] == 58000 and note["client_name"] == "Wanjiru Holdings"
    assert [i["amount"] for i in note["items"]] == [45000, 5000]
    assert new_note(c, client)["number"] == f"FN-{year}-0002"
    assert new_note(c, client, vat_rate=0)["amount"] == 50000
    r = c.post("/api/v1/billing", json={"number": note["number"], "items": LINES}, headers=CSRF)
    assert r.status_code == 409
    assert c.post("/api/v1/billing", json={"items": []}, headers=CSRF).status_code == 422
    assert c.post("/api/v1/billing", json={"items": [{"description": "x", "hours": 1, "rate": -5}]},
                  headers=CSRF).status_code == 422


def test_part_then_full_payment_and_removal(ctx):
    c, client = setup(ctx)
    note = new_note(c, client)
    r = pay(c, note, 20000)
    assert r.status_code == 201, r.text
    assert (r.json()["status"], r.json()["paid"], r.json()["balance"]) == ("Partial", 20000, 38000)
    assert r.json()["payments"][0]["method"] == "M-Pesa" and r.json()["payments"][0]["recorded_by"] == "acc"
    assert r.json()["payments"][0]["reference"] == "QK7H2X9P"

    assert pay(c, note, 38000.01).status_code == 422          # more than the balance
    assert pay(c, note, 100, method="Bitcoin").status_code == 422
    assert pay(c, note, 0).status_code == 422

    r = pay(c, note, 38000, method="Bank transfer", reference="EFT-554")
    assert (r.json()["status"], r.json()["balance"]) == ("Paid", 0)
    assert pay(c, note, 1).status_code == 422                  # nothing left to pay

    first = r.json()["payments"][0]["id"]
    r = c.delete(f"/api/v1/billing/{note['id']}/payments/{first}", headers=CSRF)
    assert (r.json()["status"], r.json()["paid"], len(r.json()["payments"])) == ("Partial", 38000, 1)


def test_editing_amounts_only_before_payment(ctx):
    c, client = setup(ctx)
    note = new_note(c, client)
    r = c.put(f"/api/v1/billing/{note['id']}", json={"items": [{"description": "Advice", "hours": 2, "rate": 10000}],
                                                      "vat_rate": 0}, headers=CSRF)
    assert r.status_code == 200 and r.json()["amount"] == 20000 and len(r.json()["items"]) == 1
    r = c.put(f"/api/v1/billing/{note['id']}", json={"vat_rate": 16}, headers=CSRF)  # VAT alone keeps the lines
    assert r.json()["amount"] == 23200 and r.json()["items"][0]["description"] == "Advice"
    pay(c, note, 1000)
    r = c.put(f"/api/v1/billing/{note['id']}", json={"items": LINES}, headers=CSRF)
    assert r.status_code == 409
    r = c.put(f"/api/v1/billing/{note['id']}", json={"notes": "Pay to account 0123", "due": "2030-01-31"}, headers=CSRF)
    assert r.status_code == 200 and r.json()["notes"] == "Pay to account 0123"


def test_status_follows_due_date(ctx):
    c, client = setup(ctx)
    past = (datetime.utcnow() - timedelta(days=3)).isoformat()
    overdue = new_note(c, client, due=past)
    assert overdue["status"] == "Overdue"
    part = new_note(c, client, due=past)
    assert pay(c, part, 1000).json()["status"] == "Overdue"       # balance still due after the due date
    done = new_note(c, client, due=past)
    assert pay(c, done, 58000).json()["status"] == "Paid"
    future = new_note(c, client, due=(datetime.utcnow() + timedelta(days=30)).isoformat())
    assert future["status"] == "Pending"

    # Fee notes that pass their due date later are picked up when the list is read.
    async def backdate():
        from sqlalchemy import text
        async with ctx["db"].engine.begin() as conn:
            await conn.execute(text("UPDATE invoices SET due = now() - interval '1 day' WHERE id = :i"), {"i": future["id"]})
    ctx["run"](backdate)
    statuses = {n["id"]: n["status"] for n in c.get("/api/v1/billing").json()}
    assert statuses[future["id"]] == "Overdue"
    assert {n["id"] for n in c.get("/api/v1/billing", params={"status": "Overdue"}).json()} == {
        overdue["id"], part["id"], future["id"]}


def test_void_needs_reason_no_payments_and_is_final(ctx):
    c, client = setup(ctx)
    note = new_note(c, client)
    p = pay(c, note, 5000).json()["payments"][0]["id"]
    url = f"/api/v1/billing/{note['id']}"
    assert c.post(f"{url}/void", json={"reason": "x"}, headers=CSRF).status_code == 422
    assert c.post(f"{url}/void", json={"reason": "Raised against wrong client"}, headers=CSRF).status_code == 409
    c.delete(f"{url}/payments/{p}", headers=CSRF)
    r = c.post(f"{url}/void", json={"reason": "Raised against wrong client"}, headers=CSRF)
    assert r.status_code == 200
    assert (r.json()["status"], r.json()["void_reason"], r.json()["balance"]) == ("Void", "Raised against wrong client", 0)

    assert c.post(f"{url}/void", json={"reason": "again"}, headers=CSRF).status_code == 409
    assert pay(c, note, 10).status_code == 409
    assert c.put(url, json={"notes": "x"}, headers=CSRF).status_code == 409
    assert c.delete(url, headers=CSRF).status_code == 405                  # never deleted
    assert c.get(url).json()["status"] == "Void"
    assert [n["id"] for n in c.get("/api/v1/billing", params={"status": "Void"}).json()] == [note["id"]]
    assert note["id"] not in [n["id"] for n in c.get("/api/v1/billing", params={"status": "Pending"}).json()]

    async def audit_changes():
        from sqlalchemy import text
        async with ctx["db"].engine.connect() as conn:
            return (await conn.execute(text(
                "SELECT changes FROM audit_events WHERE entity_type = 'invoice' AND action = 'update' "
                "AND entity_id = :i"), {"i": note["id"]})).scalars().all()
    assert any(ch.get("void_reason") == [None, "Raised against wrong client"] for ch in ctx["run"](audit_changes))


def test_summary_excludes_voided(ctx):
    c, client = setup(ctx)
    a, b = new_note(c, client), new_note(c, client)
    pay(c, a, 29000)
    c.post(f"/api/v1/billing/{b['id']}/void", json={"reason": "Duplicate"}, headers=CSRF)
    s = c.get("/api/v1/billing/summary").json()
    assert (s["billed"], s["collected"], s["outstanding"], s["collection_rate"]) == (58000, 29000, 29000, 50.0)
    clients = c.get("/api/v1/clients").json()
    assert clients[0]["total_billed"] == 58000


def test_pdf_fee_note(ctx):
    c, client = setup(ctx)
    note = new_note(c, client, notes="Please pay via M-Pesa Paybill 123456 <script>")
    pay(c, note, 10000)
    r = c.get(f"/api/v1/billing/{note['id']}/pdf")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content.startswith(b"%PDF") and len(r.content) > 1500
    assert f'fee-note-{note["number"]}.pdf' in r.headers["content-disposition"]
    c.delete(f"/api/v1/billing/{note['id']}/payments/{c.get(f'/api/v1/billing/{note['id']}').json()['payments'][0]['id']}",
             headers=CSRF)
    c.post(f"/api/v1/billing/{note['id']}/void", json={"reason": "Test void"}, headers=CSRF)
    assert c.get(f"/api/v1/billing/{note['id']}/pdf").content.startswith(b"%PDF")


def test_who_can_do_what(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("assoc@f.ke", m.UserRole.associate), ("acc@f.ke", m.UserRole.accounts),
                            ("para@f.ke", m.UserRole.paralegal)])
    c = ctx["client"]
    sign_in(c, "assoc@f.ke")
    note = new_note(c)                                            # associates raise fee notes...
    assert pay(c, note, 100).status_code == 403                   # ...but don't record money
    assert c.post(f"/api/v1/billing/{note['id']}/void", json={"reason": "nope"}, headers=CSRF).status_code == 403
    sign_in(c, "acc@f.ke")
    assert pay(c, note, 100).status_code == 201
    sign_in(c, "para@f.ke")
    assert c.get(f"/api/v1/billing/{note['id']}").status_code == 403
    assert c.get(f"/api/v1/billing/{note['id']}/pdf").status_code == 403
