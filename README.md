# Practice Desk

A multi-tenant document workspace for accounting firms: upload client documents, get asynchronous extraction/OCR with
per-value provenance, search them with hybrid retrieval, and ask questions that are answered **only from cited evidence**.

> **Live demo:** http://13.210.190.46 (plain **HTTP**, no HTTPS). Deployed on one Amazon EC2 instance running Docker Compose
> (nginx + React build, FastAPI, Celery worker with beat, Redis), with **Supabase PostgreSQL (pgvector)**, **Supabase Storage**
> (S3 API) and **Gemini** for answer text. Registration is open: create your own firm, or use the temporary demo login from the
> submission form. Test results are split into *local* and *production* in section 17, and what has **not** been verified is listed
> in *Known limitations* (section 21).

## 1. Project overview
Built for the UBI SDE "Practice Desk" take-home (`UBI_SDE_Practice_Desk_Assignment.pdf`, fixtures in `fixtures/`).
Firms → client workspaces → documents; every read path is tenant-scoped.

## 2. Problem statement
Accounting practices receive invoices, credit notes, registers, notices, agreements and scans for many clients. Staff must (a) turn
them into trustworthy structured data without silent errors, (b) find a single buried clause quickly, (c) never see another client's
or firm's data, and (d) trust that AI answers are backed by the exact page they came from.

## 3. Features
- Auth (Argon2 + JWT), firms, firm roles (owner/admin/accountant), client workspaces, per-client assignment, client users, invitations.
- Batch upload (PDF/PNG/JPEG), magic-byte validation, exact-file dedup per workspace, immediate 202 acknowledgement.
- Celery pipeline with persisted job state, bounded retries, leases, sweeper recovery, per-firm OCR fairness, safe manual retry.
- Per-page native-vs-OCR routing; OpenCV preprocessing + Tesseract; invoice/credit-note parsing with totals reconciliation,
  provenance (page, bbox, source text, method, confidence), warnings for mismatches / low-confidence / invalid identifiers.
- Clause-aware chunking, pgvector + BM25 + RRF retrieval, conflict/cross-reference surfacing, abstention, Redis cache with HIT/MISS.
- Gemini answers constrained to evidence with server-side citation validation; evidence is shown even if the model is unavailable.
- React UI: dashboard, clients, drag-and-drop upload with live status, document inspector (pdf.js + bbox highlights), chat with
  clickable citations, team/access management, JSON export.

## 4. Architecture overview
See `HLD/` (system diagram: `HLD/architecture-diagram.mmd`) and `LLD/` (sequence: `LLD/upload-to-search-sequence.mmd`).
React SPA → FastAPI (stateless; `AccessService` authorisation) → Postgres+pgvector (state of record), Redis (broker, OCR slots,
cache), Celery workers (extract → index), object storage (originals), Gemini (answer text only), local Sentence-Transformers (embeddings).

## 5. Technology stack
React 18, TypeScript, Vite, Tailwind, TanStack Query, Axios, react-router, pdf.js · FastAPI, Pydantic v2, SQLAlchemy 2, Alembic, PyJWT,
Argon2 · PostgreSQL 16 + pgvector · Celery 5 + Redis 7 · PyMuPDF, OpenCV, Tesseract 5 · sentence-transformers (all-MiniLM-L6-v2) ·
rank-bm25 · Gemini via `google-genai` · Docker/Compose · Vitest, Playwright, pytest.

## 6. Project structure
```
backend/   app/{api,core,db,models,repositories,schemas,services,storage,workers}  migrations/  scripts/  tests/  Dockerfile
frontend/  src/{pages,components,layouts,context,services,types,utils,__tests__}  e2e/  Dockerfile  nginx.conf
HLD/ LLD/  design documents (diagrams are Mermaid .mmd)
evaluation/ test-cases.md, evaluation-results.md (generated), implementation-notes.md, demo-scenarios.md
fixtures/  supplied demo documents          docker-compose.yml  render.yaml  Makefile  .env.example
REQUIREMENTS.md  ARCHITECTURE_DECISIONS.md  IMPLEMENTATION_PLAN.md  PHASE_PROGRESS.md  DEPLOYMENT.md  FINAL_SUBMISSION_CHECKLIST.md
```

## 7. Prerequisites
Docker Desktop (Compose v2) is all you need to run everything. For frontend development/tests outside Docker: Node 20+ (tested on 22).
Python 3.12 + Tesseract only if you run the backend outside Docker.

## 8. Local setup (quick start)
```bash
cp .env.example .env              # then optionally set GEMINI_API_KEY (git-ignored)
docker compose up -d --build      # db, redis, api (:8000), worker
docker compose exec api python -m scripts.seed --upload     # demo firms/users/clients + uploads all fixtures
cd frontend && npm ci && npm run dev                          # UI on http://localhost:5173
```
API docs: http://localhost:8000/docs · Health: http://localhost:8000/api/health.
Alternatively run the UI in Docker: `docker compose --profile full up -d --build` → http://localhost:8080.

## 9. Environment variables
All are documented with placeholders in `.env.example` (never commit `.env`). Key ones: `GEMINI_API_KEY`, `JWT_SECRET`, `DATABASE_URL`,
`REDIS_URL`, `CORS_ORIGINS`, `STORAGE_BACKEND` (`local|s3`) + `S3_*`, limits (`MAX_UPLOAD_MB`, `MAX_FILES_PER_BATCH`, …),
`MAX_JOB_ATTEMPTS`, `OCR_SLOTS_PER_FIRM`, `ENABLE_FAULT_INJECTION`, `ENV` (`production` refuses weak secrets), `VITE_API_URL` (build-time).

## 10. Database setup
Compose runs `pgvector/pgvector:pg16`. The first migration creates the `vector` extension. Data persists in the `pgdata` volume.

## 11. Migration commands
```bash
docker compose exec api alembic upgrade head          # also run automatically when the api container starts
docker compose exec api alembic revision --autogenerate -m "msg"   # after changing models
```

## 12. Redis setup
`redis:7-alpine` with `maxmemory 256mb`, policy `volatile-lru`; it is the broker, the per-firm OCR slot store and the retrieval cache.

## 13. Backend startup (without Docker)
```bash
cd backend && pip install -r requirements.txt   # needs Tesseract on PATH, Postgres+pgvector and Redis reachable via .env
alembic upgrade head && uvicorn app.main:app --reload --port 8000
```

## 14. Celery worker startup
```bash
celery -A app.workers.celery_app worker -B -l INFO -c 2 -Q extract_native,extract_ocr,index   # -B runs the 60 s recovery sweeper
```

## 15. Frontend startup
`cd frontend && npm ci && npm run dev` (dev server :5173) · `npm run build` (static bundle in `dist/`). The API base URL comes from `VITE_API_URL`.

## 16. Docker setup
`docker compose up -d --build` · `docker compose --profile full up -d --build` (adds the nginx-served UI on :8080) · `docker compose down -v` wipes data.
Fixtures are mounted read-only at `/fixtures` in the api container.

## 17. Testing instructions
```bash
docker compose exec api pytest tests -q                      # backend (needs the stack: real Postgres, Redis, Tesseract)
cd frontend && npm test                                       # Vitest unit/component tests
cd frontend && npx playwright install chromium && npx playwright test   # e2e; needs the stack + `scripts.seed --upload`
docker compose exec api python -m scripts.run_evaluation     # 13 repeatable live checks -> evaluation/evaluation-results.md
docker compose exec api sh scripts/s3_selfcheck.sh           # S3 storage backend vs a local S3 emulator (installs moto in the container)
```
Only the Celery broker transport and the Gemini call are replaced in tests (clearly named `sent`/`FakeLLM`).

**Local results (Docker Compose stack on the author's machine)**
- Backend `pytest`: **106 passed, 1 skipped**, run on 2026-12-19 against a local Postgres/pgvector + Redis with the Gemini key blank.
  The skipped test is the S3 test, which needs an endpoint (it passed against an emulator via `s3_selfcheck.sh` earlier).
- Frontend: `tsc` clean and Vitest **11 passed**, run on 2026-12-18 (during the final audit).
- Earlier local runs, **not repeated** since: Playwright e2e **5 passed** and the evaluation harness **13/13** (2026-12-17, real
  Gemini configured; see `evaluation/evaluation-results.md`).

**Production results (public URL http://13.210.190.46, 2026-12-18/19)**
- `scripts.remote_smoke` (register, upload, worker to READY, search, cache MISS then HIT, cited chat answer) passed; it deletes only
  its own rows.
- A scripted run of 61 API checks through the public URL (isolation matrix, invitations, client user, dedup, corrupt file, cache
  stale-prevention, chat isolation, the Juniper/Meridian/Cedar evidence searches, one real Gemini answer) passed. One check was a
  test-script omission and passed when retried correctly. All test data was removed afterwards.
- Not run: Playwright e2e against production, a fresh-clone setup, a 50-PDF workspace, a restart or crash test on the EC2 host.

## 18. API documentation
Written contract: `LLD/api-contracts.md`. FastAPI's generated OpenAPI UI is at `/docs` on the API container (port 8000 locally). In the
EC2 deployment nginx proxies only `/api/`, so that page is **not** exposed on the public URL.

## 19. Demo credentials and seeded accounts
`python -m scripts.seed` creates **local demo** users (`<key>@demo.example.com`, password `SEED_DEMO_PASSWORD`, default `DemoPass#2026`):
`owner.a` (Aster & Co owner: Juniper Transit + Meridian Venue Works), `alice` (accountant, Juniper only), `bob` (accountant, Meridian only),
`owner.b` (Birch Partners owner: Cedar Fulfilment), `carol` (accountant, Birch), `dave` (client user, Cedar only), `eve` (solo firm).
Never seed demo users on a public deployment without changing `SEED_DEMO_PASSWORD`.
The **live deployment has no seeded accounts**: register a new firm on the Register page (open registration), or use the temporary
demo login given in the submission form. The fixture files are not in this repository; upload them from the assignment ZIP.

## 20. Deployment instructions
See `DEPLOYMENT.md`. **What is deployed:** one Amazon EC2 instance (Ubuntu 24.04, c7i-flex.large: 2 vCPU, 4 GiB RAM, plus a 2 GiB swap
file) running `docker-compose.ec2.yml`: an nginx container serving the React build and proxying `/api/`, the FastAPI container, a Celery
worker with the beat sweeper, and Redis. State is in **Supabase PostgreSQL** (pgvector, session pooler, SSL) and original files are
in a private **Supabase Storage** bucket (S3 API); answers come from **Gemini** (`gemini-3.5-flash-lite` with a fallback model).
The site is served over **plain HTTP** (no domain or TLS), registration is open, and it is a single host with no autoscaling.
`render.yaml` is an alternative Render blueprint that was **never run**; the free tier's 512 MB RAM is too small for the worker
(torch + OCR), so paid instances are assumed in it.

## 21. Known limitations
Product limits:
- Handwritten annotations are detected and flagged for review but **not fully transcribed**.
- OCR can misread identifiers (flagged for review, never repaired).
- No Postgres RLS, rate limiting, token revocation, MFA or password reset; no reranker; rules were tuned on the supplied fixture families.
- BM25 is computed in-process (fine to about 10⁴ chunks per workspace).
- **HTTPS is not configured** (plain HTTP on the EC2 demo); registration is open; one host, no high availability.

Not verified (stated so you can reproduce or discount them):
- The 50-PDF-per-workspace cap is enforced but was only tested with the limit lowered; a full 50-PDF workspace was not loaded.
- The final Cedar claim-deadline answer, including how the model explains the conflict between the general and the special clause,
  was not run in the live UI. Evidence retrieval for it was checked on production.
- Production runs of the three Gemini scenario questions were not all performed; one real Gemini answer was checked on production.
- Production restart or crash behaviour was not tested (containers are configured `restart: unless-stopped`).
- A fresh-clone local setup and Playwright e2e were not run in the final audit.

Details: `evaluation/implementation-notes.md`.

## 22. Security considerations
See `HLD/security-and-tenancy.md`: 404/403 policy, composite FKs, central authorization, magic-byte validation, hashed invitation
tokens, no secrets in the repo, CORS allow-list, production boot guard, evidence-only LLM prompting with validated citations.

## 23. AI APIs and external tools used
- **Gemini** (`gemini-3.5-flash-lite`, configurable) via `google-genai`: final answer generation only, with bounded retries on 429/5xx and an automatic fallback model (`GEMINI_FALLBACK_MODEL`, default `gemini-3.1-flash-lite`) inside a 60 s budget. Receives retrieved evidence passages
  of the asked workspace; no tools. Requires your own key.
- **Sentence-Transformers** `all-MiniLM-L6-v2`: local embeddings (no data leaves the machine).
- **Tesseract OCR**, **OpenCV**, **PyMuPDF**: local extraction.
- **Claude Code (Anthropic)** was used as an AI coding assistant to write and test this codebase and its documentation; all behaviour
  claims in the docs are tied to executed tests or evaluation checks.
