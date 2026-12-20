# Operations

How LexPro is run in production: environments, logs, errors, uptime, backups and restores.

## Environments

| Environment | Address | Deployed from | Database |
|---|---|---|---|
| **Production** | https://lexpro-ruby.vercel.app | `main` | Neon `lexpro-db`, Frankfurt |
| **Staging** | https://lexpro-git-staging-stephen-gaitas-projects.vercel.app | `staging`, which the **Staging** workflow resets to `main` on every merge | Neon branch for the `staging` preview |
| **PR previews** | one per pull request (link in the PR) | the PR branch | Neon branch per preview |

Staging and previews use Vercel's **Preview** environment variables (`ENVIRONMENT=staging` and their own `SECRET_KEY`/`ENCRYPTION_KEY`). They sit behind Vercel's login, so only members of the Vercel team can open them.

> **Client data in staging and previews.** Neon creates each preview database as a branch of production, so staging and previews start with a copy of production data. That's fine while only test data exists. Before real firms onboard, switch Preview to a separate staging database with seeded test data. In Vercel → Storage → lexpro-db → *Connect*, untick Preview branches and point Preview's `DATABASE_URL` at that database.

## Logs and request IDs

- Every API response carries `X-Request-ID`. A 5xx error message in the app ends with `(ref xxxxxxxx)`, the last 8 characters of that ID.
- API logs are JSON, one object per line: `ts`, `level`, `msg`, `request_id`, `method`, `path` (no query string), `status`, `duration_ms`, `tenant_id`, `user_id`, `env`.
- **Find a request:** Vercel → lexpro → **Logs**, search the ref or request ID.
- Settings: `LOG_FORMAT` (`json`, or `text` for local dev), `LOG_LEVEL` (default `INFO`).

## Error tracking (Sentry)

Off until a DSN is set.
1. Create a free account at sentry.io with two projects: **Python (FastAPI)** and **React**.
2. In Vercel → Environment Variables, for **Production** and **Preview**:
   - `SENTRY_DSN`: the FastAPI project's DSN.
   - `NEXT_PUBLIC_SENTRY_DSN`: the React project's DSN.
3. Redeploy.

Events are scrubbed before they leave LexPro:
- no cookies, auth headers, request bodies or query strings;
- users identified by id only, plus `tenant_id` and `request_id` tags;
- in the browser, UI-click, input and console breadcrumbs are dropped.

## Uptime

The **Uptime** workflow checks every 10 minutes that:
- `/api/health/ready` says `ready` (the database answers and the schema is at the latest migration);
- `/login` is served.

After 3 failed tries it opens a GitHub issue labelled **incident**, which emails you if you watch the repo. When the checks pass again it closes the issue. To change the address checked, set the repository variable `PRODUCTION_URL`.

GitHub pauses scheduled workflows in repositories with no activity for 60 days; a push re-enables them. For phone/SMS alerts, add an external monitor (e.g. Better Stack or UptimeRobot) on the same `/api/health/ready` URL.

## Backups

Two layers:

1. **Neon point-in-time restore.** Neon keeps the database's history, so you can branch or restore to a moment in the past. The window depends on the Neon plan: hours on Free, days on paid plans. This is the fastest fix for "someone deleted something an hour ago".
2. **Nightly encrypted dump.** The **Nightly backup** workflow runs at 04:17 Nairobi time:
   - It runs `pg_dump` (custom format) and encrypts the output with [age](https://age-encryption.org) **before it touches disk**.
   - It uploads the result to Cloudflare R2 with a checksum file, and deletes dumps older than 30 days.
   - Only the age **private key** can decrypt the dumps.

### One-time setup

1. **Keys**, on your own computer: `age-keygen -o lexpro-backup.key`.
   - The public key (`age1…`) is printed and is safe to share.
   - Store `lexpro-backup.key` in your password manager. **Without it, the backups can't be read.**
2. **R2 bucket:** in Cloudflare, create a bucket `lexpro-backups`, and an API token with Object Read & Write on that bucket only.
3. **GitHub** → repo → Settings → Secrets and variables → Actions:
   - **Variables:**
     - `BACKUP_AGE_RECIPIENT`: the `age1…` public key.
     - `BACKUP_S3_ENDPOINT`: `https://<account-id>.r2.cloudflarestorage.com`.
     - `BACKUP_DEST`: `s3://lexpro-backups/production`.
   - **Secrets:**
     - `BACKUP_DATABASE_URL`: Neon's *unpooled* connection string (Neon console → Connect, pooling off).
     - `BACKUP_S3_ACCESS_KEY_ID` and `BACKUP_S3_SECRET_ACCESS_KEY`: from the R2 token.
     - `BACKUP_AGE_IDENTITY`: the contents of `lexpro-backup.key`. This is for the automated restore drill; see the trade-off below.
4. Actions → **Nightly backup** → *Run workflow*, then Actions → **Restore drill** → *Run workflow*. The drill's summary shows the restore time.

**Trade-off of `BACKUP_AGE_IDENTITY`.** With the private key in GitHub, the weekly drill proves every week that backups restore. The cost is that someone who controls your GitHub account could read the backups (they'd still need the R2 token). If you'd rather keep the key offline, leave that secret out and run the drill by hand once a month (below).

### Restore drill

The **Restore drill** workflow runs on Mondays and on demand:
1. It downloads the newest dump and checks its sha256.
2. It decrypts it and runs `pg_restore` into a fresh Postgres 17.
3. It checks the schema version and row counts, and writes the timings to the run summary.

If any step fails, it opens an issue.

**By hand**, on any machine with Postgres 17 client tools, `age` and the AWS CLI:

```bash
createdb restore_test
BACKUP_DEST=s3://lexpro-backups/production S3_ENDPOINT=https://<account>.r2.cloudflarestorage.com \
AWS_ACCESS_KEY_ID=… AWS_SECRET_ACCESS_KEY=… AWS_DEFAULT_REGION=auto \
AGE_IDENTITY_FILE=lexpro-backup.key RESTORE_DATABASE_URL=postgresql://localhost/restore_test \
ops/restore_drill.sh
```

### Restoring production for real

1. **Recent mistake:** use Neon point-in-time restore. Create a branch at the moment before the mistake, check it, then make it the primary.
2. **Neon unavailable or history too short:**
   1. Create a new Neon database.
   2. Run `ops/restore_drill.sh` with `RESTORE_DATABASE_URL` pointing at it.
   3. Update `DATABASE_URL`/`DATABASE_URL_UNPOOLED` in Vercel and redeploy. Startup migrations bring the schema up to date if the dump is older.
3. Record what happened and the data-loss window in the incident issue. Under the Data Protection Act, tell the ODPC within 72 hours if personal data was lost or exposed.

## Incident checklist

1. Check the **incident** issue and the failing run's output: which check failed?
2. Open `/api/health/ready`:
   - `database: down` means a Neon problem (check Neon status, connection limits).
   - `degraded` with an old `schema` means a migration didn't apply (check the startup logs for `lexpro.migrate`).
3. Look in Vercel → Deployments: did a deploy just go out? Use **Instant Rollback** to go back to the previous deployment.
4. Search the logs and Sentry for the request IDs in error reports.
5. Write up the cause and the fix in the incident issue before closing it.
