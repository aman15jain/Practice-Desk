# Demo Scenarios 1–5: how each is reproduced

Setup once: `docker compose up -d --build && docker compose exec api python -m scripts.seed --reset --upload`
(password for every demo login = `SEED_DEMO_PASSWORD`, default `DemoPass#2026`; users `<key>@demo.example.com`).

| # | Scenario (assignment p3) | Reproduce interactively (UI) | Automated evidence |
|---|---|---|---|
| 1 | Text + scanned invoice: rows, total, handwritten note | Sign in `owner.a` → Juniper Transit → open `01_steel_tax_invoice.pdf` (native) and `02_timber_handwritten_scan.pdf` (OCR); click rows/fields to see bbox highlights; *Warnings* tab shows the −75.00 `TOTAL_MISMATCH` and `LOW_CONFIDENCE_OCR` regions (handwriting is flagged, never turned into data) | evaluation E01, E02, E04; `test_extraction.py` |
| 2 | Buried clause + unanswerable query | `owner.b` → Cedar Fulfilment → Ask AI → scope `02_vendor_agreement_24_pages.pdf` → "What is the deadline to notify an incident?" (clause 13.2, p13, plus the general p1 clause). Then "What is the CEO's favourite colour?" → "Not found in the indexed documents." | E06, E08, E09; `test_retrieval_cache_chat.py` |
| 3 | Upload during query, duplicate, same name/different file, corrupted file, transient retry | Upload a fixture twice (duplicate banner); upload `04_OCR_And_Recovery/corrupted_invoice_expected_failure.pdf` (FAILED with message; other files unaffected; Retry button); ask a question while files are processing (answers use READY documents only). Transient fault: `POST /api/jobs/debug/fault` (needs `ENABLE_FAULT_INJECTION=true`) | E11, E12; `test_upload_dedup.py`, `test_jobs_recovery.py` (transient failure → bounded retry, worker death, lost message, duplicate delivery) |
| 4 | ≥6 evaluation checks, repeat-query cache reuse, one limitation | `make eval` → `evaluation/evaluation-results.md`; ask the same question twice in the UI and watch the `cache MISS` → `cache HIT` badge | E01–E13 (E07 = cache), limitation in implementation-notes.md |
| 5 | Two firms, 2+ clients, steel question differs, cross-client/firm denial, concurrent firms | `owner.a` (Aster & Co: Juniper, Meridian) vs `owner.b` (Birch Partners: Cedar). Ask the steel question in each workspace; sign in `alice` (Juniper only: Meridian is absent from the switcher and the API returns 403), `dave` (client user, Cedar only) | E10; `test_scenario_isolation.py` (9 tests) |
