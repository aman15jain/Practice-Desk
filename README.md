# Practice Desk

A multi-tenant document workspace for accounting firms: upload client documents, get asynchronous extraction/OCR with
per-value provenance, search them with hybrid retrieval, and ask questions that are answered **only from cited evidence**.

> Status: all code runs and is tested locally with Docker Compose. **It has not been deployed** (no hosting credentials were
> available), and **real Gemini generation has not been exercised** (no API key was available). See *Known limitations*.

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
Last recorded results (this repository, local Docker stack): backend **100 passed, 1 skipped** (the skipped one is the S3 test, which
needs an endpoint; it passes against the emulator via `s3_selfcheck.sh`), frontend **8 passed**, e2e **5 passed**, evaluation **13/13**.
Only the Celery broker transport and the Gemini call are replaced in tests (clearly named `sent`/`FakeLLM`).

## 18. API documentation
OpenAPI at `/docs`; written contract in `LLD/api-contracts.md`.

## 19. Demo credentials and seeded accounts
`python -m scripts.seed` creates **local demo** users (`<key>@demo.example.com`, password `SEED_DEMO_PASSWORD`, default `DemoPass#2026`):
`owner.a` (Aster & Co owner: Juniper Transit + Meridian Venue Works), `alice` (accountant, Juniper only), `bob` (accountant, Meridian only),
`owner.b` (Birch Partners owner: Cedar Fulfilment), `carol` (accountant, Birch), `dave` (client user, Cedar only), `eve` (solo firm).
Never seed demo users on a public deployment without changing `SEED_DEMO_PASSWORD`.

## 20. Deployment instructions
`DEPLOYMENT.md` and `render.yaml`. Summary: Render Postgres (pgvector) + Key Value (Redis) + API web service + worker + static site, with
S3-compatible object storage (Render disks are ephemeral). The author's verified deployment is a single Amazon EC2 host (`docker-compose.ec2.yml`, live at http://13.210.190.46, HTTP only; see
`DEPLOYMENT.md`). The Render blueprint was never run; the free tier's 512 MB RAM is too small for the worker (torch + OCR), so paid
instances are assumed in `render.yaml`.

## 21. Known limitations
no handwriting recognition (flagged, not transcribed) · OCR can misread identifiers (flagged for review) ·
no Postgres RLS, rate limiting, token revocation, MFA or password reset · no reranker · rules tuned on the supplied fixture families ·
HTTP only on EC2 (no TLS) · BM25 computed in-process (fine to ~10⁴ chunks/workspace). Details: `evaluation/implementation-notes.md`.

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
