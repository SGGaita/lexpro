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

5. **Deploy.** Pushing to `main` deploys production; every PR gets a preview URL with both services.
6. **Check it.** `https://<deployment>/api/health` returns `{"status":"healthy","environment":"production"}`; `/` loads the app; `/prototype` loads the prototype. Then create the first firm at `/onboarding`.

## Limits that shape the code

- **Request bodies are capped at 4.5 MB.** Large document uploads must go straight from the browser to R2 with a presigned URL (tracked in the documents work).
- **No always-on worker.** Background jobs (eTIMS submission, reminders, PDFs) use Vercel Queues / Schedules instead of Celery (affects issue #10).
- **Schema changes:** tables are still created on startup; Alembic migrations (#4) must land before real client data.

## Local development

- Docker: `cp .env.example .env`, fill it in, `docker compose up --build` → http://localhost (API docs at `/api/docs`).
- Without Docker: `vercel dev` from the repo root runs both services, or run uvicorn and `npm run dev` separately with `NEXT_PUBLIC_API_URL=http://localhost:8000/api/v1`.
