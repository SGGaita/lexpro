"""Issue #4: migrations, exact money, pagination, constant-query lists, enum validation."""
import asyncio
from contextlib import contextmanager

from dbkit import CSRF, TEST_DB, ctx, env, make_firm, sign_in  # noqa: F401
from sqlalchemy import event, text

# ── Migrations ────────────────────────────────────────────────────────────────

def test_schema_built_from_migrations_matches_models(ctx):
    from alembic.autogenerate import compare_metadata
    from alembic.runtime.migration import MigrationContext

    def diff(sync_conn):
        mc = MigrationContext.configure(sync_conn, opts={"compare_type": True})
        return compare_metadata(mc, ctx["db"].Base.metadata), mc.get_current_revision()

    async def go():
        async with ctx["db"].engine.connect() as conn:
            return await conn.run_sync(diff)
    changes, revision = ctx["run"](go)
    assert changes == [], f"Models and migrations differ: {changes}"
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from app.migrate import ALEMBIC_INI
    assert revision == ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()


def test_legacy_create_all_database_is_stamped_and_upgraded(ctx):
    """Production predates migrations: tables exist, no alembic_version, money stored as floats."""
    from alembic import command
    from sqlalchemy.ext.asyncio import create_async_engine
    from sqlalchemy.pool import NullPool

    from app.migrate import _config, run_migrations

    base, _, _ = TEST_DB.rpartition("/")
    legacy_url = f"{base}/lexpro_legacy_test"

    async def go():
        admin = create_async_engine(f"{base}/postgres", poolclass=NullPool, isolation_level="AUTOCOMMIT")
        async with admin.connect() as c:
            await c.exec_driver_sql("DROP DATABASE IF EXISTS lexpro_legacy_test")
            await c.exec_driver_sql("CREATE DATABASE lexpro_legacy_test")
        await admin.dispose()

        legacy = create_async_engine(legacy_url, poolclass=NullPool)
        async with legacy.begin() as conn:
            await conn.run_sync(lambda sc: command.upgrade(_config(sc), "0001"))
            await conn.exec_driver_sql("DROP TABLE alembic_version")
            await conn.exec_driver_sql(
                "INSERT INTO tenants (id, name, color, plan, is_active, onboarding_complete, storage_provider, created_at) "
                "VALUES ('11111111-1111-1111-1111-111111111111', 'T', '#fff', 'professional', true, true, 'lexpro_managed', now())")
            await conn.exec_driver_sql(
                "INSERT INTO invoices (id, tenant_id, number, amount, paid, status, issued, created_at) VALUES "
                "('22222222-2222-2222-2222-222222222222', '11111111-1111-1111-1111-111111111111', 'INV-1', "
                "0.1 + 0.2, 1234.565, 'pending', now(), now())")
        await run_migrations(legacy)
        await run_migrations(legacy)  # second run is a no-op
        async with legacy.connect() as conn:
            version = (await conn.execute(text("SELECT version_num FROM alembic_version"))).scalar()
            amount, paid, kind = (await conn.execute(
                text("SELECT amount, paid, pg_typeof(amount)::text FROM invoices"))).one()
        await legacy.dispose()
        return version, amount, paid, kind

    version, amount, paid, kind = asyncio.run(go())
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    from app.migrate import ALEMBIC_INI
    assert version == ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()
    assert kind == "numeric"
    assert str(amount) == "0.30" and str(paid) == "1234.57"


# ── Money ─────────────────────────────────────────────────────────────────────

def test_invoice_totals_are_exact(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("p@firm.ke", m.UserRole.partner)])
    c = ctx["client"]
    sign_in(c, "p@firm.ke")
    r = c.post("/api/v1/billing", json={"number": "FN-1", "vat_rate": 0, "items": [
        {"description": "Drafting", "hours": 1.5, "rate": 3333.33},   # 4999.995 -> 5000.00
        {"description": "Filing", "hours": 1, "rate": 0.1},
        {"description": "Copies", "hours": 1, "rate": 0.2},
    ]}, headers=CSRF)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["amount"] == 5000.30 and isinstance(body["amount"], float)
    assert sorted(i["amount"] for i in body["items"]) == [0.1, 0.2, 5000.0]

    inv = body["id"]
    r = c.post(f"/api/v1/billing/{inv}/payments", json={"amount": 5000.30, "method": "M-Pesa"}, headers=CSRF)
    assert r.json()["status"] == "Paid" and r.json()["balance"] == 0


def test_time_entry_amount_is_exact(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("a@firm.ke", m.UserRole.associate)])
    c = ctx["client"]
    sign_in(c, "a@firm.ke")
    r = c.post("/api/v1/time", json={"description": "Call", "hours": 0.1, "rate": 33333.33}, headers=CSRF)
    assert r.status_code == 201, r.text
    assert r.json()["amount"] == 3333.33 and r.json()["rate"] == 33333.33


# ── Enum validation ───────────────────────────────────────────────────────────

def test_status_and_priority_are_validated(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("p@firm.ke", m.UserRole.partner)])
    c = ctx["client"]
    sign_in(c, "p@firm.ke")
    assert c.post("/api/v1/cases", json={"title": "X", "status": "Bogus"}, headers=CSRF).status_code == 422
    assert c.post("/api/v1/cases", json={"title": "X", "priority": "Urgent!"}, headers=CSRF).status_code == 422
    r = c.post("/api/v1/cases", json={"title": "Land dispute", "status": "Pending", "priority": "High"}, headers=CSRF)
    assert r.status_code == 201, r.text
    assert (r.json()["status"], r.json()["priority"]) == ("Pending", "High")
    r = c.put(f"/api/v1/cases/{r.json()['id']}", json={"status": "Closed"}, headers=CSRF)
    assert r.status_code == 200 and r.json()["status"] == "Closed"
    assert c.get("/api/v1/cases?status=Closed").json()[0]["title"] == "Land dispute"
    assert c.get("/api/v1/cases?status=Nope").status_code == 422
    assert c.post("/api/v1/calendar", json={"title": "Mention", "date": "2027-01-15T09:00:00", "type": "Party"},
                  headers=CSRF).status_code == 422
    r = c.post("/api/v1/calendar", json={"title": "Mention", "date": "2027-01-15T09:00:00", "type": "Deadline"},
               headers=CSRF)
    assert r.status_code == 201 and r.json()["type"] == "Deadline"


# ── Pagination ────────────────────────────────────────────────────────────────

def test_pagination_and_total_header(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("p@firm.ke", m.UserRole.partner)])
    c = ctx["client"]
    sign_in(c, "p@firm.ke")
    for i in range(7):
        c.post("/api/v1/clients", json={"name": f"Client {i}"}, headers=CSRF)
    r = c.get("/api/v1/clients?limit=3&skip=0")
    assert r.headers["X-Total-Count"] == "7" and len(r.json()) == 3
    page3 = c.get("/api/v1/clients?limit=3&skip=6").json()
    assert [x["name"] for x in page3] == ["Client 6"]
    assert c.get("/api/v1/clients?limit=501").status_code == 422
    assert c.get("/api/v1/clients?skip=-1").status_code == 422


# ── Constant query count ──────────────────────────────────────────────────────

@contextmanager
def count_queries(ctx):
    engine = ctx["db"].engine.sync_engine
    seen = []

    def before(conn, cursor, statement, *a):
        seen.append(statement)
    event.listen(engine, "before_cursor_execute", before)
    try:
        yield seen
    finally:
        event.remove(engine, "before_cursor_execute", before)


def _seed(c, n, tag):
    staff = c.get("/api/v1/staff").json()[0]["id"]
    for i in range(n):
        cl = c.post("/api/v1/clients", json={"name": f"{tag} client {i}"}, headers=CSRF).json()["id"]
        case = c.post("/api/v1/cases", json={"title": f"{tag} case {i}", "client_id": cl,
                                             "assigned_user_id": staff}, headers=CSRF).json()["id"]
        c.post("/api/v1/billing", json={"number": f"{tag}-{i}", "client_id": cl,
                                        "items": [{"description": "Work", "hours": 1, "rate": 100, "case_id": case}]}, headers=CSRF)
        c.post("/api/v1/documents", json={"name": f"{tag} doc {i}", "case_id": case}, headers=CSRF)
        c.post("/api/v1/calendar", json={"title": f"{tag} ev {i}", "date": "2027-02-01T09:00:00",
                                         "case_id": case, "lawyer_id": staff}, headers=CSRF)
        c.post("/api/v1/time", json={"hours": 1, "rate": 100, "case_id": case}, headers=CSRF)


LISTS = ["/api/v1/clients", "/api/v1/cases", "/api/v1/billing", "/api/v1/documents",
         "/api/v1/calendar", "/api/v1/time", "/api/v1/staff"]


def test_list_endpoints_use_constant_number_of_queries(ctx):
    m = ctx["models"]
    make_firm(ctx, "Firm", [("p@firm.ke", m.UserRole.partner)])
    c = ctx["client"]
    sign_in(c, "p@firm.ke")

    def counts():
        out = {}
        for path in LISTS:
            with count_queries(ctx) as seen:
                r = c.get(path)
            assert r.status_code == 200, (path, r.text)
            out[path] = (len(seen), len(r.json()))
        return out

    _seed(c, 2, "small")
    small = counts()
    _seed(c, 10, "big")
    big = counts()
    for path in LISTS:
        if path != "/api/v1/staff":
            assert big[path][1] > small[path][1], path  # more rows came back...
        assert small[path][0] > 0, "query counter saw nothing"
        assert big[path][0] == small[path][0], f"{path}: {small[path][0]} queries for {small[path][1]} rows, {big[path][0]} for {big[path][1]}"
