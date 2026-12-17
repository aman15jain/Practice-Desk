# Implementation Notes

## What was built (and how it is verified)
Multi-tenant document workspace: JWT/Argon2 auth → firm/client/role authorization in one `AccessService` →
content-addressed upload with exact-file dedup → Celery pipeline (extraction, then indexing) with DB-held retry state,
leases and a sweeper → deterministic invoice parser with per-value provenance → clause-aware chunking, pgvector + BM25 +
RRF retrieval with a Redis cache → Gemini answers constrained to retrieved evidence, with server-side citation checks →
React UI with PDF viewer + bbox highlights.

Verification: 100 backend tests (+1 S3 test run against an emulator) (real Postgres/pgvector/Redis/Tesseract/embeddings), 8 Vitest tests, 5 Playwright e2e tests,
13 harness checks against the live stack (`evaluation-results.md`). Mocked: only the Celery broker transport in unit tests
(real stage code still runs through a `Worker` harness; the live stack uses the real worker) and the Gemini call in chat
contract tests (labelled `FakeLLM`).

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
1. **Gemini generation is unverified.** No API key was available during development. The provider code, structured-output
   schema and citation validation are tested with a labelled fake; the first real call may need prompt/schema tuning.
2. **Handwriting.** Tesseract cannot read handwriting. Handwritten regions are located, flagged (`LOW_CONFIDENCE_OCR`, bbox +
   source text) and excluded from structured data. *Next improvement:* optional vision-model transcription of flagged regions
   only, shown as "suggested" until a human accepts it.
3. **OCR identifier errors.** The scanned manufacturer registration yields `OODEMOXO105A12xX`; it fails the GSTIN format check
   and is flagged for review rather than corrected.
4. No Postgres row-level security (isolation is enforced in the application layer + composite foreign keys).
5. No cross-encoder reranking; logout is stateless (token expiry only); LLM-assisted extraction fill is not implemented.
6. Search quality was tuned on the 10 supplied fixtures; there is no large-corpus relevance benchmark.
