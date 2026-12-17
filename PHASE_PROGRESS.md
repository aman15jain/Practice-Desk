# Phase Progress

Legend: ✅ done and verified by an executed test · 🟡 implemented, partially verified · ⏳ not started · ⛔ blocked

| Phase | Status | Evidence |
|---|---|---|
| 0 Analysis & planning | ✅ | REQUIREMENTS.md, ARCHITECTURE_DECISIONS.md, IMPLEMENTATION_PLAN.md |
| 1 Foundation | ✅ | `docker compose up`: api healthy; `/api/health` reports database, pgvector, redis ok; Celery worker answers `/api/health/worker`; Alembic migration `0001` applies on an empty DB (run by the test session) |
| 2 Auth & multi-tenancy | ✅ | `tests/test_auth_tenancy.py`: 15 tests pass |
| 3 Upload, storage, dedup | ✅ | `tests/test_upload_dedup.py`: 11 tests pass |
| 4 Extraction & OCR | ✅ | `tests/test_extraction.py`: 24 tests pass (real Tesseract 5.5 in the container) |
| 5 Celery processing & recovery | ✅ | `tests/test_jobs_recovery.py`: 13 pass; real worker processed all 10 fixtures to READY |
| 6 Indexing & retrieval | ✅ | clause 13.2 (p13) ranked #1 for the deadline query; page-1 general clause surfaced via cross-reference following |
| 7 Chat, citations, cache | ✅ (LLM mocked in tests) | `tests/test_retrieval_cache_chat.py` 24 pass. **Real Gemini never exercised: no key supplied** |
| 8 Frontend | ✅ | `tsc` clean; Vitest 8 pass; production build OK; Docker image builds; Playwright e2e 5 pass against the live stack (RBAC switcher, inspector bbox highlight, search + cache HIT, duplicate upload) |
| 9 Evaluation & demos | ✅ (Gemini unverified) | `scripts/run_evaluation.py` 13/13 pass on the live stack; `evaluation/*` written; found and fixed a real row-dropping bug (residual scan tilt) |
| 10 HLD/LLD completion | ✅ | all required HLD (7) and LLD (11) files; schema doc reconciled with the real DB; RLS claim corrected |
| 11 Production readiness | ✅ except deploy | production boot guard, DATABASE_URL normalisation, S3 backend fixed + verified vs emulator, `.dockerignore`, `render.yaml`, `DEPLOYMENT.md`, README. **Not deployed (no credentials)** |
| 12 Final audit | ✅ | `FINAL_SUBMISSION_CHECKLIST.md`, `SUBMISSION_SUMMARY.md` (placeholders for URL/SHA), traceability matrix updated |

## Backend test status (last full run)
`docker compose exec api pytest tests` → **100 passed, 1 skipped** in ~50 s (skipped = S3 test, needs an endpoint; passes against a moto S3 emulator via `scripts/s3_selfcheck.sh`). Mocked: Celery broker transport (messages captured, real stage functions executed) and Gemini (`FakeLLM`, only in chat contract tests). Real: Postgres+pgvector, Redis, PyMuPDF, Tesseract, OpenCV, sentence-transformers, BM25, filesystem storage.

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
- Real Gemini requires `GEMINI_API_KEY` in a git-ignored `.env` (user-supplied; not present).

## Remaining blockers (so far)
- ⛔ Gemini API key: answers are generated only when supplied; without it the API reports `llm_status="unavailable"` and still returns the cited evidence.
- ⛔ Render deployment: requires the user's Render account/credentials and an S3-compatible bucket.

## Final blockers / unverified
- ⛔ Real Gemini call never made (no key). `E09` asserts the degraded path until a key is set.
- ⛔ Render deployment not performed; `render.yaml` unvalidated by Render; paid instance sizes assumed.
- ⛔ Git: nothing staged/committed/pushed, per instruction. User must create the repo and commit.
- Not implemented: Postgres RLS, rate limiting, token revocation, reranking, handwriting transcription.
