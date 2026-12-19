# Testing

CI (`.github/workflows/ci.yml`) runs three jobs on every pull request. All three must pass before merging.

| Job | What it runs |
|---|---|
| **backend** | `ruff check` · Alembic upgrade → `alembic check` → downgrade → upgrade · `pytest` against Postgres 16 with coverage (summary on the run page, HTML report as an artifact) |
| **frontend** | `eslint .` · `next build` |
| **e2e** | Seeds a firm, starts the API and the built frontend, then Playwright: sign in → dashboard → open a matter |

## Backend

```bash
cd backend
pip install -r requirements-dev.txt
export TEST_DATABASE_URL=postgresql+asyncpg://postgres:postgres@localhost:5432/lexpro_test
pytest -q --cov          # needs a Postgres you can drop and recreate the public schema in
ruff check .             # --fix sorts imports and removes unused ones
```

Each test module rebuilds the schema **from migrations only**, then each test starts from empty tables.

Helpers in `tests/dbkit.py`:
- `make_firm(ctx, name, [(email, role), …])` creates a firm with users.
- `sign_in(client, email)` signs in, and enrols two-step verification where the role needs it.
- `two_firms(ctx)` gives firm A and a firm B full of records, for isolation tests.

What the suites guard:
- `test_permissions.py` checks that every write route refuses every role lacking its permission, and fails if a new write route has no entry.
- `test_tenant_isolation.py` checks that firm A gets 404 on every route that takes firm B's id, never sees B's data in any list or report, and can't link its records to B's.
- `test_audit.py` checks that every client-data write is audited and the log can't be changed.
- `test_data_foundations.py` checks migrations against the models, the legacy-database upgrade, exact money, paging and constant query counts.
- `test_auth.py` covers cookies, refresh rotation, firm picker, two-step verification and lockout.

## End-to-end

```bash
cd backend && ENVIRONMENT=development python -m app.scripts.e2e_seed && uvicorn app.main:app --port 8000 &
cd frontend && API_PROXY_URL=http://127.0.0.1:8000 npx next build
API_PROXY_URL=http://127.0.0.1:8000 npx playwright test            # add PLAYWRIGHT_CHANNEL=chrome to use an installed Chrome
```

`API_PROXY_URL` makes Next.js forward `/api` to the local API, so the browser sees one origin as it does on Vercel.
