# Deployment Guide

**Status: deployed on Amazon EC2 at http://13.210.190.46 (plain HTTP, no HTTPS).** The Render blueprint in this file was never run;
it is kept as an alternative. The EC2 steps are in the last section.

## What is deployed (verified 2026-12-18/19)
| Part | Where | Notes |
|---|---|---|
| Host | Amazon EC2, Ubuntu 24.04, c7i-flex.large (2 vCPU, 4 GiB RAM), 30 GiB gp3, 2 GiB swap, Elastic IP, region ap-southeast-2 (Sydney) | one host, no autoscaling or high availability |
| Containers | `docker-compose.ec2.yml`: `web` (nginx: React build + proxy of `/api/`), `api` (FastAPI), `worker` (Celery + beat sweeper, concurrency 2), `redis` | all `restart: unless-stopped`; the Docker service is enabled at boot |
| Database | **Supabase PostgreSQL** with pgvector (session pooler, SSL required), eu-central-1 | remote from the host, so every query pays network latency (search MISS about 1.5 s, HIT about 0.25 s in the audit) |
| Files | **Supabase Storage**, private bucket, S3 protocol (`STORAGE_BACKEND=s3`) | no files on the EC2 disk |
| LLM | **Gemini** (`gemini-3.5-flash-lite`, fallback `gemini-3.1-flash-lite`, retries inside a 60 s budget) | key stays in the server `.env` |
| Config | `ENV=production`, fault injection off, CORS limited to the site's origin, JWT secret of at least 32 characters | checked in the running container |

**Disclosed limitations of this deployment**
- **HTTP only.** There is no domain and no TLS certificate, so browsers show "Not secure". HTTPS needs a domain name plus a TLS terminator.
- **Open registration:** anyone with the URL can create a firm. There is no rate limiting.
- **SSH** is restricted to the operator's current IP in the security group, so the rule must be updated when that IP changes.
- **Restart behaviour was not tested.** Restart policies are configured, but the instance and containers were not rebooted to prove recovery.
- The OpenAPI page (`/docs`) is not exposed through the public nginx; the contract is in `LLD/api-contracts.md`.
- Not load-tested, and not tested from several networks.

## Alternative: Render Blueprint (never run)
Nothing in this part has been executed on Render. The parts that do not depend on Render (Docker builds, Compose, migrations, the S3
backend against Supabase Storage and an emulator, the production boot guard) were verified separately.

### Components
| Component | Render resource | Notes |
|---|---|---|
| Frontend | Static Site (`frontend/`, `npm ci && npm run build`, publish `dist`) | set `VITE_API_URL` to the API's public URL **before** building; add rewrite `/* → /index.html` |
| API | Web Service, Docker (`backend/Dockerfile`) | health check `/api/health`; the container runs `alembic upgrade head` then uvicorn on `$PORT` |
| Worker | Background Worker, Docker, same image | `celery -A app.workers.celery_app worker -B -l INFO -c 1 -Q extract_native,extract_ocr,index` (`-B` = recovery sweeper; run exactly **one** beat) |
| Postgres | **Supabase** PostgreSQL | pgvector is available on Supabase; the first migration runs `CREATE EXTENSION IF NOT EXISTS vector`. Use the **Session pooler** connection string (IPv4; the direct `db.<ref>.supabase.co` host is IPv6-only and unreachable from IPv4-only networks and some hosts). SSL is forced for remote hosts |
| Redis | Render Key Value | policy `volatile-lru`; `REDIS_URL` shared by API and worker |
| Object storage | **Supabase Storage** (S3 protocol) | private bucket + S3 access keys from Supabase → Storage → S3 Connection. `STORAGE_BACKEND=s3`, `S3_ENDPOINT_URL=https://<ref>.storage.supabase.co/storage/v1/s3`, `S3_BUCKET`, `S3_ACCESS_KEY`, `S3_SECRET_KEY`, `S3_REGION` (project region). **Required**: Render disks are ephemeral, and API and worker are separate containers that must see the same files. Any other S3-compatible store also works |

`render.yaml` encodes this as a Blueprint (New → Blueprint → select the repo). Review the plans first.

### Steps (Render)
1. Push the repository to GitHub (you do this; the build tooling never ran `git push`).
2. Create the private Supabase Storage bucket and S3 access keys (Supabase dashboard). Keep the bucket private: files are served only through the authorised API.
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
otherwise), `STORAGE_BACKEND=s3` + `S3_*`, `DATABASE_URL` (postgres:// URLs are accepted and normalised to psycopg 3; `sslmode=require` is added for remote hosts; URL-encode special characters in the password, e.g. `@` → `%40`; pool size via `DB_POOL_SIZE`/`DB_MAX_OVERFLOW`; Alembic must use a port-5432 URL, never the 6543 transaction pooler), `REDIS_URL`,
`CORS_ORIGINS`, `ENABLE_FAULT_INJECTION=false`. The worker needs the same `DATABASE_URL`, `REDIS_URL` and `S3_*`.

## Free-tier reality check
The worker loads torch + the embedding model (~1 GB RAM) and runs Tesseract; the API loads the embedding model for query encoding.
Render's free and Starter plans (512 MB) will be OOM-killed. `render.yaml` therefore uses the Standard plan (2 GB) for both the API and the worker. A cheaper split is possible by moving
query embedding behind a hosted embedding API (not implemented).

## CORS
`CORS_ORIGINS` is a comma-separated allow-list; credentials are disabled (bearer tokens). A wrong value shows up in the browser as
blocked requests with a working `/api/health` — check it first.

## Rollback / operations
Migrations are forward-only in practice; take a Postgres backup before deploying a new migration. Stuck jobs recover automatically
(sweeper); FAILED documents can be retried from the UI.

## Verifying storage and database before deploying
```bash
# real PDF round trip (upload, download, byte-compare, delete) against the storage in your environment
docker compose run --rm --no-deps -T -e STORAGE_BACKEND=s3 -e S3_ENDPOINT_URL -e S3_BUCKET -e S3_ACCESS_KEY -e S3_SECRET_KEY -e S3_REGION api python -m scripts.storage_check
# database: SSL, pgvector, schema vs models, CRUD + vector search (rolled back)
docker compose run --rm --no-deps -T -e DATABASE_URL api python -m scripts.db_check
# full stack on remote DB + storage, then self-cleaning end-to-end smoke test
docker compose -p pdsupabase -f docker-compose.yml -f docker-compose.supabase.yml up -d redis api worker
docker compose -p pdsupabase -f docker-compose.yml -f docker-compose.supabase.yml exec api python -m scripts.remote_smoke
```
(export the variables from `.env` into your shell first; never paste them on the command line.)


## Amazon EC2 deployment steps (what the author actually deployed)

Verified deployment: Ubuntu 24.04, c7i-flex.large (2 vCPU, 4 GiB), 30 GiB gp3, 2 GiB swap, Elastic IP. Security group: 80/443 open, 22 limited to the operator's IP.

1. Install Docker (`curl -fsSL https://get.docker.com | sudo sh`), then `git clone` this repository.
2. Copy a production `.env` to the server over `scp` (never via Git). It holds `DATABASE_URL` (Supabase Session Pooler), `S3_*` (Supabase Storage), `GEMINI_API_KEY`, `JWT_SECRET` (32+ chars), and `PUBLIC_URL=http://<elastic-ip>` (used as CORS origin).
3. `docker compose -f docker-compose.ec2.yml up -d --build` starts `web` (nginx serving the SPA and proxying `/api/` to the API), `api`, `worker` (Celery + beat) and `redis`. The compose file forces `ENV=production`, `STORAGE_BACKEND=s3` and fault injection off.
4. Verify: `curl http://<ip>/api/health`; self-cleaning end-to-end test:
   `docker compose -f docker-compose.ec2.yml exec api python -m scripts.remote_smoke --api http://web --fixture <pdf>`.

Limits: plain HTTP (add a domain + TLS terminator for HTTPS); registration is open; one host, no autoscaling.

Operations notes (EC2): redeploy with `git pull && docker compose -f docker-compose.ec2.yml up -d --build` (config-only change about 10 s; code change 1 to 2 min; new Python dependencies 5 to 10 min). SSH is restricted to the operator's current IP in the security group, so update that rule when the IP changes. `GEMINI_MODEL`, `GEMINI_FALLBACK_MODEL`, `LLM_ATTEMPTS_PER_MODEL` and `LLM_TOTAL_BUDGET_SECONDS` can be set in the server `.env`.
