# Deployment Guide (Render)

**Status: not deployed.** No Render account or credentials were available while building this, so nothing below has been executed
on Render. Everything *except* the Render-specific parts has been verified locally (Docker builds, Compose, migrations, S3 backend
against an S3 emulator, production boot guard). Do not treat any URL as live until you have deployed and verified it yourself.

## Components
| Component | Render resource | Notes |
|---|---|---|
| Frontend | Static Site (`frontend/`, `npm ci && npm run build`, publish `dist`) | set `VITE_API_URL` to the API's public URL **before** building; add rewrite `/* → /index.html` |
| API | Web Service, Docker (`backend/Dockerfile`) | health check `/api/health`; the container runs `alembic upgrade head` then uvicorn on `$PORT` |
| Worker | Background Worker, Docker, same image | `celery -A app.workers.celery_app worker -B -l INFO -c 1 -Q extract_native,extract_ocr,index` (`-B` = recovery sweeper; run exactly **one** beat) |
| Postgres | Render Postgres | pgvector is available; the first migration runs `CREATE EXTENSION vector` |
| Redis | Render Key Value | policy `volatile-lru`; `REDIS_URL` shared by API and worker |
| Object storage | any S3-compatible bucket (Cloudflare R2, AWS S3, Backblaze B2) | **required**: Render disks are ephemeral, and the API and worker are separate containers that must see the same files |

`render.yaml` encodes this as a Blueprint (New → Blueprint → select the repo). Review the plans first.

## Steps
1. Push the repository to GitHub (you do this; the build tooling never ran `git push`).
2. Create the bucket and an access key pair with read/write on it. Keep it private.
3. Render → New → Blueprint → select the repo. Fill the `sync: false` variables:
   `GEMINI_API_KEY`, `S3_ENDPOINT_URL`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `CORS_ORIGINS` (the static site's origin, e.g.
   `https://practicedesk-web.onrender.com`, no trailing slash), `VITE_API_URL` (the API origin).
4. Deploy. Check `GET {API}/api/health` → `{"status":"ok", checks: database/pgvector/redis ok, "llm_configured": true}`.
5. Seed a demo (optional, **change the password first**): in the API service shell,
   `SEED_DEMO_PASSWORD='<strong value>' python -m scripts.seed --upload` (fixtures are not baked into the image; copy `fixtures/` in
   or upload via the UI instead).
6. Verify the live app yourself: register → create client → upload a PDF → wait for READY → open inspector → ask a question → repeat it
   and confirm `cache HIT`.

## Environment variables (production)
Same names as `.env.example`. Required in production: `ENV=production`, a random `JWT_SECRET` ≥ 32 chars (the API refuses to boot
otherwise), `STORAGE_BACKEND=s3` + `S3_*`, `DATABASE_URL` (postgres:// URLs are accepted and normalised to psycopg 3), `REDIS_URL`,
`CORS_ORIGINS`, `ENABLE_FAULT_INJECTION=false`. The worker needs the same `DATABASE_URL`, `REDIS_URL` and `S3_*`.

## Free-tier reality check
The worker loads torch + the embedding model (~1 GB RAM) and runs Tesseract; the API loads the embedding model for query encoding.
A 512 MB free instance will be OOM-killed. `render.yaml` therefore uses paid instance types. A cheaper split is possible by moving
query embedding behind a hosted embedding API (not implemented).

## CORS
`CORS_ORIGINS` is a comma-separated allow-list; credentials are disabled (bearer tokens). A wrong value shows up in the browser as
blocked requests with a working `/api/health` — check it first.

## Rollback / operations
Migrations are forward-only in practice; take a Postgres backup before deploying a new migration. Stuck jobs recover automatically
(sweeper); FAILED documents can be retried from the UI.
