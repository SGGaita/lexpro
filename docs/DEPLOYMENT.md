# Deploying LexPro to Vercel

LexPro runs as **one Vercel project with two services** ([Vercel Services](https://vercel.com/docs/services), beta), configured in the root `vercel.json`:

| Path | Service | Source |
| --- | --- | --- |
| `/api/*` (incl. `/api/v1/*`, `/api/health`, `/api/docs`) | FastAPI on the Python runtime | `backend/` (`app.main:app`) |
| everything else | Next.js | `frontend/` |
| `/prototype` | static clickable prototype | `frontend/public/prototype/index.html` |

The database is hosted PostgreSQL (Neon, added from the Vercel Marketplace). Documents go to Cloudflare R2.

## One-time setup

1. **Plan.** Vercel's Hobby plan is for personal, non-commercial use. A paying law-firm SaaS needs the **Pro** plan.
2. **Import the repo.** vercel.com → *Add New… → Project* → import `SGGaita/lexpro`. Leave **Root Directory** at the repository root (where `vercel.json` is). Vercel reads `services` from `vercel.json`; if the Framework Preset is not detected as *Services*, pick it.
3. **Add Postgres.** Project → *Storage* → *Create database* → **Neon** (Marketplace) → connect it to Production, Preview and Development. This sets `DATABASE_URL` (pooled). Use a separate Neon branch for Preview so previews never touch production data.
4. **Set environment variables** (Project → *Settings* → *Environment Variables*). Generate fresh secrets; never reuse the ones that were in the old public `backend/.env`.

   | Variable | Production | Notes |
   | --- | --- | --- |
   | `ENVIRONMENT` | `production` | `staging` for Preview |
   | `DEBUG` | `false` | |
   | `SECRET_KEY` | 48+ random chars | `python -c "import secrets; print(secrets.token_urlsafe(48))"` |
   | `ENCRYPTION_KEY` | Fernet key | `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` |
   | `DATABASE_URL` | set by Neon | `postgres://…?sslmode=require` is converted for asyncpg automatically |
   | `R2_ACCOUNT_ID`, `R2_ACCESS_KEY_ID`, `R2_SECRET_ACCESS_KEY`, `R2_BUCKET_NAME` | your R2 bucket | Required: Vercel's disk is temporary, uploads would be lost without R2 |
   | `CORS_ORIGINS` | `["https://<your-domain>"]` | Only needed if another origin calls the API |
   | `APP_BASE_URL` | `https://<your-domain>` | |
   | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REDIRECT_URI` | optional | Redirect: `https://<your-domain>/api/v1/gcal/oauth/callback` |

   Preview deployments need their own `ENVIRONMENT=staging`, `SECRET_KEY` and `ENCRYPTION_KEY` (different values from production). Without a fixed `SECRET_KEY`, each serverless instance would invent its own and sessions would break at random.

   Optional auth settings (defaults shown): `ACCESS_TOKEN_EXPIRE_MINUTES=15`, `REFRESH_TOKEN_EXPIRE_DAYS=14`, `LOGIN_MAX_FAILURES=5`, `LOGIN_LOCKOUT_MINUTES=15`, `MFA_REQUIRED_ROLES=Admin,Senior Partner,Partner`.

5. **Deploy.** Pushing to `main` deploys production; every PR gets a preview URL with both services.
6. **Check it.** `https://<deployment>/api/health` returns `{"status":"healthy","environment":"production"}`; `/` loads the app; `/prototype` loads the prototype. Then create the first firm at `/onboarding`.

## Limits that shape the code

- **Request bodies are capped at 4.5 MB.** Large document uploads must go straight from the browser to R2 with a presigned URL (tracked in the documents work).
- **No always-on worker.** Background jobs (eTIMS submission, reminders, PDFs) use Vercel Queues / Schedules instead of Celery (affects issue #10).
- **Schema changes:** tables are still created on startup; Alembic migrations (#4) must land before real client data.

## Local development

- Docker: `cp .env.example .env`, fill it in, `docker compose up --build` → http://localhost (API docs at `/api/docs`).
- Without Docker: `vercel dev` from the repo root runs both services, or run uvicorn and `npm run dev` separately with `NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1`.

## Sessions and sign-in (issue #2)

- Sign-in sets two httpOnly cookies: `lexpro_access` (15 min, path `/api`) and `lexpro_refresh` (14 days, path `/api/v1/auth`, rotated on every use). Both are `Secure` outside development and `SameSite=Lax`. No token is ever readable from JavaScript.
- Every state-changing request must send `X-LexPro-CSRF: 1`; `lib/api.js` does this.
- Admins, Senior Partners and Partners must set up two-step verification before using the app. A firm admin can reset a colleague's two-step verification from the Staff page.

## Database migrations (issue #4)

Schema changes go through Alembic (`backend/migrations`). Nothing calls `create_all` any more.

- **Vercel:** the API applies pending migrations when an instance starts (`RUN_MIGRATIONS_ON_STARTUP=true`, the default). A Postgres transaction-level advisory lock lets only one instance migrate at a time, and it works through Neon's pooled endpoint. Once the schema is current this costs one query per cold start.
- **Docker:** the container runs `python -m app.migrate` before `uvicorn` and sets `RUN_MIGRATIONS_ON_STARTUP=false`.
- **Databases created before migrations** (tables, but no `alembic_version`) are stamped at the baseline `0001` automatically, then upgraded.
- **New migration:** change the models, then `cd backend && alembic revision --autogenerate -m "what changed"`, read the generated file, and commit it. CI runs upgrade → `alembic check` → downgrade → upgrade on every PR.

Money columns are `NUMERIC(14,2)` (exact to the cent); the API still sends plain JSON numbers.

## Lists and paging

Every list endpoint takes `skip` and `limit` (default 100, max 500) and returns the total in the `X-Total-Count` header. Each list runs a fixed number of queries, whatever the number of rows.

## Audit log (issue #5)

- Every create, update and delete of client data (clients, matters, fee notes and their lines, documents, calendar, time, KYC, staff, firm profile, storage settings) writes an `audit_events` row with a field-level before/after diff, the user, IP and browser. Document downloads are logged too.
- Recording happens in a SQLAlchemy `before_flush` hook (`backend/app/audit.py`), so new routes are covered automatically. Bulk `update()`/`delete()` statements bypass it and must call `log_event()`.
- Passwords and storage keys are never copied into the log (shown as `•••`).
- The table is append-only: a database trigger rejects `UPDATE` and `DELETE`. Admin and Compliance can read and export it at **/audit**.
