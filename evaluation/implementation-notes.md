# Implementation Notes

## What was built (and how it is verified)
Multi-tenant document workspace: JWT/Argon2 auth → firm/client/role authorization in one `AccessService` →
content-addressed upload with exact-file dedup → Celery pipeline (extraction, then indexing) with DB-held retry state,
leases and a sweeper → deterministic invoice parser with per-value provenance → clause-aware chunking, pgvector + BM25 +
RRF retrieval with a Redis cache → Gemini answers constrained to retrieved evidence, with server-side citation checks →
React UI with PDF viewer + bbox highlights.

## Verification, local versus production
**Local (Docker Compose on the author's machine).** Backend: 106 passed, 1 skipped (run 2026-12-19; real Postgres/pgvector, Redis,
Tesseract and embeddings; the skipped test is the S3 test, which needs an endpoint and passed against an emulator earlier). Frontend:
`tsc` clean and 11 Vitest tests passed (2026-12-18). Earlier and **not repeated** since: 5 Playwright e2e tests and the 13-check
evaluation harness (`evaluation-results.md`, 2026-12-17, real Gemini configured, E09 passed). Mocked in tests: only the Celery broker
transport (real stage code still runs through a `Worker` harness) and the Gemini call in chat contract tests (labelled `FakeLLM`).

**Production (public URL http://13.210.190.46, Amazon EC2 + Supabase Postgres and Storage + Gemini).** `scripts.remote_smoke` passed
on 2026-12-18, at the first deploy and again after the final redeploy. On 2026-12-19 a scripted run of 61 API checks through the public URL passed
(60 first time; the one miss was a test-script omission that passed when retried with a real file). It covered: two firms, an
unassigned accountant and a client user, the denial matrix on every read and write surface, batch upload and background processing
to READY, duplicate upload, a corrupt PDF failing without blocking others, an unsupported file type, firm A querying while firm B's
upload was processing, cache MISS then HIT and a MISS after a new document became READY, chat-session isolation, an honest
no-answer, and one real Gemini answer with a citation. All test data was removed afterwards.

**Gemini.** Real generation has been exercised: E09 passed with a real key locally (2026-12-17) and cited answers were produced on
production. During testing Gemini returned 503 "high demand" repeatedly for the primary model, so the provider now retries
transient errors and falls back to a second model inside a 60 s budget (6 unit tests; also exercised against real Gemini from a
developer machine, including a forced fallback). A fallback taking over on the EC2 host has not been observed.

## Decisions worth knowing
- Extraction is rule-based on OCR/native word boxes, not LLM-based: numbers are never "improved". Mismatches are reported
  (`TOTAL_MISMATCH`, `ROW_ARITHMETIC_MISMATCH`); null ≠ 0; identifiers are format-checked and flagged, never repaired.
- Retry bounds live in the database (`attempt`/`max_attempts`), not in Celery, so they survive worker loss and restarts.
- The cache key contains firm, client, `index_version`, model, config hash and filter; `index_version` is bumped in the
  same transaction that flips a document READY, so a stale hit is structurally impossible.

## A real defect the evaluation found
The first live evaluation run failed E02. The timber scan's page 1 had a residual tilt of ~1° after OCR deskew; words at
the right edge sat ~27 px lower than the row's left edge, more than the row-clustering tolerance, so every table row was
split in two and **16 of 24 line items were silently dropped** (the row sum was 92,160 instead of 232,036). The unit tests
had not caught it because their scans were clean. Fix: `layout._residual_slope` estimates the remaining tilt with a
projection-profile search and rows are clustered on the tilt-compensated baseline (it returns 0 for clean pages, so native
PDFs are unaffected). Regression tests: `test_scanned_timber_invoice_keeps_all_rows_despite_residual_scan_tilt`,
`test_residual_slope_ignores_clean_pages`. After the fix all 24 rows are read, rows reconcile with the printed subtotal,
and only the intentional −75.00 discrepancy remains.

## Known limitations (stated, not hidden)
1. **Gemini scenario coverage is incomplete.** Real answers work, but the three assignment scenario questions were not all run
   end to end through Gemini on production, and the final Cedar claim-deadline answer (how the model explains the general
   clause versus the special condition and the service notice) was not run in the live UI. Evidence retrieval for it was checked
   on production. Earlier, for an incident-notice phrasing, the answer cited only clause 13.2 and did not surface the general clause conflict.
2. **Handwriting.** Tesseract cannot read handwriting. Handwritten regions are located, flagged (`LOW_CONFIDENCE_OCR`, bbox +
   source text) and excluded from structured data. *Next improvement:* optional vision-model transcription of flagged regions
   only, shown as "suggested" until a human accepts it.
3. **OCR identifier errors.** The scanned manufacturer registration yields `OODEMOXO105A12xX`; it fails the GSTIN format check
   and is flagged for review rather than corrected.
4. No Postgres row-level security (isolation is enforced in the application layer + composite foreign keys).
5. No cross-encoder reranking; logout is stateless (token expiry only); LLM-assisted extraction fill is not implemented.
6. Search quality was tuned on the 10 supplied fixtures; there is no large-corpus relevance benchmark.
7. **50 PDFs per workspace** is enforced by configuration and unit-tested with a lowered limit; a full 50-PDF workspace was never loaded.
8. **Deployment:** HTTP only (no HTTPS), open registration, a single EC2 host, and Sydney-to-Frankfurt database latency (the document
   viewer takes several seconds to load). Restart/crash recovery was tested locally but not on the EC2 host.
9. **Not run in the final audit:** a fresh-clone local setup, Playwright e2e (locally or against production), and the evaluation
   harness. The numbers in `evaluation-results.md` come from the 2026-12-17 local run.
