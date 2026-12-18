# Phase Progress

Legend: ✅ done and verified by an executed test · 🟡 implemented, partially verified · ⏳ not started · ⛔ blocked

| Phase | Status | Evidence |
|---|---|---|
| 0 Analysis & planning | ✅ | REQUIREMENTS.md, ARCHITECTURE_DECISIONS.md, IMPLEMENTATION_PLAN.md |
| 1 Foundation | ✅ | `docker compose up`: api healthy; `/api/health` reports database, pgvector, redis ok; Celery worker answers `/api/health/worker`; Alembic migration `0001` applies on an empty DB (run by the test session) |
| 2 Auth & multi-tenancy | ✅ | `tests/test_auth_tenancy.py` passes (full suite below); isolation also checked on production (2026-12-19) |
| 3 Upload, storage, dedup | ✅ | `tests/test_upload_dedup.py` passes; duplicate upload also checked on production |
| 4 Extraction & OCR | ✅ (handwriting flagged, not transcribed) | `tests/test_extraction.py` passes (real Tesseract in the container) |
| 5 Celery processing & recovery | ✅ (restart not tested on EC2) | `tests/test_jobs_recovery.py` passes; real worker processed all 10 fixtures to READY locally and on production |
| 6 Indexing & retrieval | ✅ | clause 13.2 (p13) ranked #1 for the deadline query; page-1 general clause surfaced via cross-reference following |
| 7 Chat, citations, cache | ✅ (scenario coverage incomplete) | `tests/test_retrieval_cache_chat.py` passes (chat contract tests use a labelled `FakeLLM`). Real Gemini exercised: E09 passed locally (2026-12-17) and a cited answer was produced on production (2026-12-19). Not all three scenario questions were run through Gemini on production; the Cedar conflict explanation was not run in the live UI |
| 8 Frontend | ✅ (e2e not re-run) | `tsc` clean; Vitest 11 pass (2026-12-18); production build OK; Docker image builds; Playwright e2e 5 passed against the local stack on 2026-12-17 (RBAC switcher, inspector bbox highlight, search + cache HIT, duplicate upload), not re-run since and never run against production |
| 9 Evaluation & demos | ✅ | `scripts/run_evaluation.py` 13/13 passed on the local stack on 2026-12-17 with real Gemini (E09 passed); not re-run in the final audit; `evaluation/*` written; found and fixed a real row-dropping bug (residual scan tilt) |
| 10 HLD/LLD completion | ✅ | all required HLD (7) and LLD (11) files; schema doc reconciled with the real DB; RLS claim corrected |
| 11 Production readiness | ✅ | production boot guard, DATABASE_URL normalisation, S3 backend verified vs emulator and Supabase Storage, `.dockerignore`, `DEPLOYMENT.md`, README. **Deployed on Amazon EC2** (`docker-compose.ec2.yml`) at http://13.210.190.46 over plain HTTP. `render.yaml` was never run |
| 12 Final audit | ✅ READY WITH LIMITATIONS | final audit on 2026-12-19: `FINAL_SUBMISSION_CHECKLIST.md`, `SUBMISSION_SUMMARY.md`, traceability matrix. Limitations are listed below |

## Backend test status (last full run)
Run on 2026-12-19 against the local Docker Postgres/pgvector and Redis (Gemini key blank): **106 passed, 1 skipped** in ~50 s (skipped = S3 test, needs an endpoint; it passed against a moto S3 emulator via `scripts/s3_selfcheck.sh` earlier). Mocked: Celery broker transport (messages captured, real stage functions executed) and Gemini (`FakeLLM`, only in chat contract tests). Real: Postgres+pgvector, Redis, PyMuPDF, Tesseract, OpenCV, sentence-transformers, BM25, filesystem storage. These are local results; production was checked separately with a scripted run of API checks (see `evaluation/implementation-notes.md`).

## Bugs found by the tests and fixed (kept for the implementation notes)
1. Tax labels containing digits ("GST 18%") were not parsed → totals could not reconcile.
2. Repeated clause headings ("x.2 Operative requirement") were stripped as page headers → the agreement was never split by clause. Fixed: header/footer stripping restricted to page margins.
3. A wrapped sentence starting "01. An incident notice…" was mistaken for a section heading, truncating clause 13.2 mid-sentence. Fixed: headings must be short title-like lines.
4. "Override" cue regex matched every "Any exception must…" and pulled unrelated clauses. Tightened.
5. General-vs-specific conflict (30-day vs 14-day) was not surfaced. Added cross-reference following ("…deadline in Section 01").
6. Indexing in the same session as extraction missed un-flushed rows (autoflush off). Added explicit flush.
8. Residual scan tilt split table rows on the scanned timber invoice: 16 of 24 line items were silently dropped (found by the live evaluation, not the unit tests). Fixed with a tilt-compensated row baseline + regression tests.
7. OCR of the manufacturer registration returns a 16-character, invalid GSTIN (`OODEMOXO105A12xX`). It is now captured as a flagged, unrepaired value (`GSTIN_FORMAT_INVALID`) instead of being presented as fact.

## Environment notes
- Docker Desktop restart was needed once (the build hit "read-only file system" when C: briefly had 0 B free). Not a code issue.
- Tesseract is available **inside the Docker image only** (host install failed: no admin rights).
- Real Gemini requires `GEMINI_API_KEY` in a git-ignored `.env` (supplied by the user; never committed).

## Resolved since the first draft
- Gemini API key: supplied by the user; real answers verified locally (E09) and on production.
- Hosting: deployed on Amazon EC2 with Supabase Postgres and Storage instead of Render.
- Git: the repository is public at https://github.com/aman15jain/Practice-Desk; documentation corrections made after the final audit still need a commit by the owner.

## Open limitations and unverified items (final audit, 2026-12-19)
- Handwritten annotations are detected and flagged but not fully transcribed.
- The 50-PDF-per-workspace limit was only tested with a lowered cap, not with 50 real files.
- The Cedar claim-deadline answer, including the conflict explanation, was not run in the live UI.
- The three Gemini scenario questions were not all run on production.
- HTTPS is not configured; registration is open; single EC2 host.
- Production restart/crash behaviour was not tested.
- A fresh-clone setup and Playwright e2e were not run in the final audit.
- Not implemented: Postgres RLS, rate limiting, token revocation, reranking, handwriting transcription.
