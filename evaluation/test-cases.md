# Evaluation Test Cases

All cases are executed by `backend/scripts/run_evaluation.py` against the **running** stack (real API, Celery worker,
Postgres + pgvector, Redis, Tesseract, sentence-transformers). Run: `make eval` (writes `evaluation-results.md` and
stores one `evaluation_results` row per case). Prerequisite: `python -m scripts.seed --upload` (or `--reset --upload`).
The harness is idempotent; the cache check uses a per-run nonce so its first call is always a genuine MISS.

| ID | What is checked | Fixture / input | Pass criterion |
|---|---|---|---|
| E01 | Native invoice extraction + reconciliation | Juniper `01_steel_tax_invoice.pdf` | 30 rows, printed total = computed total = 112406.80, no TOTAL_MISMATCH |
| E02 | Intentional discrepancy is reported, source value untouched | Juniper `02_timber_handwritten_scan.pdf` (OCR, 2 pages, handwritten notes) | reconciled=false, diff −75.00, printed total stays 273877.48, exactly one TOTAL_MISMATCH with provenance |
| E03 | Credit note sign handling | Meridian `02_credit_note_with_original_reference.pdf` | doc_type=credit_note, total −2102.76, reconciled |
| E04 | Provenance completeness | all invoices/credit notes in two workspaces | every field and line item has page ≥ 1, method and a 4-number bbox |
| E05 | Uncertain identifier is flagged, not repaired | Meridian `03_manufacturer_registration_scan.pdf` | GSTIN kept as OCR-read, `needs_review`, GSTIN_FORMAT_INVALID |
| E06 | Clause-aware retrieval + conflict surfacing | Cedar 24-page agreement, "deadline to notify an incident" | top hit is clause 13.2 (page 13); general page-1 clause also in evidence |
| E07 | Redis retrieval cache | same search twice | MISS then HIT, identical chunk ids |
| E08 | Abstention | "What is the CEO's favourite colour?" | found=false, "Not found in the indexed documents.", no citations |
| E09 | Cited answer / honest degraded state | printed total of steel invoice | with key: llm_status=ok + validated citations; without key: llm_status=unavailable + evidence |
| E10 | Tenant isolation matrix | 5 cross-actor requests | other firm / other workspace 404; same-firm unassigned accountant 403 |
| E11 | Exact-file dedup | re-upload identical bytes | result=duplicate, points at the existing document, count unchanged |
| E12 | OCR images + recovery | fixture group 04 (PNG, rotated JPEG, corrupted PDF) | images READY; corrupted PDF FAILED with message; retry accepted, ends FAILED without looping |
| E13 | Hybrid retrieval on a 173-row register | Meridian GST register | results from the register with page + quote, both retrievers contributing |

Additional automated suites (not part of the harness): backend pytest (100 tests: tenancy, upload/dedup, extraction,
job state machine/recovery/fault injection, retrieval/cache/chat contract, scenario isolation), frontend Vitest (8),
Playwright e2e (5).

## Not covered / honest gaps
- Real Gemini generation (needs `GEMINI_API_KEY`); with a key E09 switches to asserting `llm_status=ok`.
- Load/throughput testing; OCR fairness is verified by the per-firm slot unit tests, not under production load.
