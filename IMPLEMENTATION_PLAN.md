# Implementation Plan

Strategy: build a thin **vertical slice first** (upload → extract → index → cited answer, tenant-safe), then widen. Each phase ends with executed tests and an honest report in `PHASE_PROGRESS.md`.

| Phase | Scope | Exit criteria (all executed, not assumed) |
|---|---|---|
| 0 | Analysis, requirements, ADRs, initial HLD/LLD | This document set |
| 1 | Scaffolding: FastAPI, SQLAlchemy+Alembic, Postgres+pgvector, Redis, Celery, Vite app, Compose, `/api/health` | `GET /api/health` shows db+redis+worker ok; migration applies on empty DB; Celery ping task runs |
| 2 | Auth, firms, memberships, clients, roles, invites, seed, AccessService, RLS | Isolation tests T-ISO/T-AUTH/T-TEN pass, including direct API calls with other firm's tokens |
| 3 | Upload + storage + SHA-256 dedup + job rows | T-UP, T-DUP pass; corrupted file rejected/queued per design |
| 4 | Extraction + OCR + invoice parser + provenance | Fixture oracles pass (Section 1 of REQUIREMENTS) |
| 5 | Celery states, retries, sweeper, fairness semaphore, fault injection | T-JOB, T-REC pass |
| 6 | Chunking, embeddings, pgvector, FTS/BM25, RRF, filters | Clause 13.2 retrieved for the deadline query in top-3 |
| 7 | Gemini RAG, citations validation, no-answer, conflicts, cache | T-RAG, T-CACHE pass (LLM mocked and labelled; real-Gemini run recorded separately) |
| 8 | Frontend, all pages wired | Vitest + Playwright flows pass |
| 9 | Evaluation harness `evaluation/` + 5 scenarios script | Results file generated from real runs |
| 10 | Finish HLD/LLD | Folder checklists complete |
| 11 | Hardening, Docker, Render blueprint, deploy if credentials | Build OK; live URL only if actually verified |
| 12 | `FINAL_SUBMISSION_CHECKLIST.md` + summary | Placeholders for URL/SHA, no invented values |

## Phase 1 file plan (next)
`backend/`: `app/main.py`, `core/{config,logging,security}.py`, `db/{base,session}.py`, `workers/celery_app.py`, `api/health.py`, `requirements.txt`, `Dockerfile`, `alembic.ini`, `migrations/`; `frontend/` via Vite template; root `docker-compose.yml`, `.env.example`, `.gitignore`, `Makefile`.

## Git rule
No `git commit`/`push` by me. `.gitignore` will exclude `.env`, `storage/`, `node_modules`, and the fixture ZIP/PDF folders that are not mine to republish (fixtures stay under `fixtures/` only if you choose to include them; they are synthetic per the README).

## Fixture handling
The ZIP is extracted for inspection into a scratch directory only. For tests I will copy fixtures to `fixtures/` (synthetic, safe to share per the README).
