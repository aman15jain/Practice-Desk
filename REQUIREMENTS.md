# Practice Desk: Requirements & Traceability

Source of truth: `UBI_SDE_Practice_Desk_Assignment.pdf` (4 pages) and the fixtures ZIP.
Status legend: ☐ not started · ◐ implemented with a stated caveat · ☑ done and verified by an executed test or evaluation check · ⛔ not done.

> Final status (Phase 12). The `T-*`/`FE-*` identifiers are the planned test names; the executed tests are in `backend/tests/*`, `frontend/src/__tests__`, `frontend/e2e` and `evaluation/test-cases.md` (E01–E13).
Nothing is marked ☑ until a test has actually run (see `evaluation/evaluation-results.md`).

## 1. Fixture inventory (observed in Phase 0)

| Client | File | Pages | Content type | Pipeline path |
|---|---|---|---|---|
| Juniper Transit | 01_steel_tax_invoice.pdf | 2 | native text, 30 line items, Northforge Steelworks | native + table reconstruction |
| | 02_timber_handwritten_scan.pdf | 2 | image only, handwriting, intentional discrepancy | OCR |
| | 03_safety_footwear_invoice.pdf | 1 | native text | native |
| Meridian Venue Works | 01_steel_distributor_invoice.pdf | 2 | native; supplier Rivetlane (distributor), "Manufacturer:" field names a different party | native |
| | 02_credit_note_with_original_reference.pdf | 1 | native; negative amounts, references original invoice | native |
| | 03_manufacturer_registration_scan.pdf | 1 | image only | OCR (manufacturer GSTIN lives here) |
| | 04_GST_sectionwise_invoice_register.pdf | 7 | native, 173 rows, repeated doc numbers = separate tax lines, credits/amendments | dense-table path |
| Cedar Fulfilment | 01_cold_chain_service_notice.pdf | 2 | native; explicitly states it does NOT set the deadline | native |
| | 02_vendor_agreement_24_pages.pdf | 24 | native; cl. 1.2 (p1) 30 days vs cl. 13.2 (p13) 14 days for cold-chain, overrides; s.11 scope clarification | clause chunking |
| | 03_mixed_packet_handwritten_receiving_log.pdf | 2 | p1 native, p2 image only | per-page routing |
| OCR & Recovery | 01_text_invoice.pdf | 1 | native, Subtotal 11,590 + handling 300 = 11,890 | native |
| | 03_scanned_invoice.png | n/a | image | OCR |
| | timber_invoice_handwritten_page.png / _rotated.jpg | n/a | image, rotated variant | OCR + deskew |
| | corrupted_invoice_expected_failure.pdf | n/a | 59-byte non-PDF | must FAIL cleanly |

Observations used only as **test oracles**, never as app logic. No fixture answer may be hardcoded.
- Juniper steel supplier: Northforge Steelworks; Meridian steel supplier: Rivetlane Metals Distribution; manufacturer field: Arcbeam Rolling Works; manufacturer GSTIN must come from the OCR'd registration, otherwise "not established".
- Cedar: claim deadline = 14 calendar days (cl. 13.2, p13), which overrides the 30-day standard (cl. 1.2, p1); the notice states no deadline.
- Arithmetic checks: Juniper steel net 95,260.00 + IGST 17,146.80 = 112,406.80.

## 2. Requirement traceability matrix

Test IDs are planned names (`T-xxx`). Implementation modules are in `backend/app/...` unless noted.

### A. Tenancy, auth, UI (20%)
| ID | Requirement (PDF ref) | Implementation | Test | Status |
|---|---|---|---|---|
| R-A1 | Sign up / login / JWT; signup never grants access to other firms (p1) | api/auth, core/security | T-AUTH-01..04 | ☑ |
| R-A2 | Firm = tenant; solo practice allowed (p1) | models Firm/FirmMembership | T-TEN-01 | ☑ |
| R-A3 | Owner/admin create clients and assign accountants; accountants switch among assigned; client users confined to own workspace (p1) | services/access, api/clients | T-TEN-02..05 | ☑ |
| R-A4 | Server-side enforcement on files, status, extraction, chat history, search, exports, citation links (p1) | one `AccessService` used by every route; tenant-scoped repositories; Postgres RLS as defence-in-depth | T-ISO-01..08 | ◐ RLS not implemented; app-layer + composite FKs verified locally, and the denial matrix was also run on production (2026-12-19) |
| R-A5 | Switching client must not reuse chat context (p1) | chat sessions bound to client_id; frontend resets state on switch | T-ISO-09, FE-02 | ☑ |
| R-A6 | Active firm + client visible in UI (p1) | layouts/AppShell | FE-02 | ☑ |
| R-A7 | ≤50 PDFs/workspace, batches, PNG/JPEG; documented limits, clear rejection (p1, p2) | services/upload, config | T-UP-01..05 | ◐ cap, batch limit (20 files per request) and rejections are unit-tested with lowered limits; a full 50-PDF workspace was never loaded |
| R-A8 | Upload, job status, inspect extraction, search, view cited evidence UI (p3) | frontend pages | FE-01..06 | ☑ |

### B. Extraction (20%)
| ID | Requirement | Implementation | Test | Status |
|---|---|---|---|---|
| R-B1 | PDF/PNG/JPEG incl. 24-page doc; reject unsupported/oversized/unreadable | extraction/router | T-EX-01, T-UP-03 | ☑ |
| R-B2 | Page-by-page transcription in reading order; keep column order and header/row/total relations | extraction/native, extraction/tables | T-EX-02..03 | ☑ |
| R-B3 | OCR legible text on scanned and mixed pages; flag ambiguous/illegible, never guess | ocr/ (OpenCV preprocess + Tesseract, per-word confidence) | T-OCR-01..03 | ◐ scanned and mixed pages are read; handwritten annotations are detected and flagged for review but not transcribed |
| R-B4 | Invoice: vendor, number, date, currency, line items (desc/qty/unit/amount), total; null ≠ 0; report total mismatch, never auto-correct | extraction/invoice, Pydantic schemas | T-INV-01..05 | ☑ |
| R-B5 | Every field/row/flag → doc ID, 1-based page, bbox or text anchor | extracted_fields.provenance | T-PROV-01 | ☑ |
| R-B6 | Transcription, structured data, warnings inspectable; JSON export | GET /api/documents/{id}/extraction, inspector UI | T-PROV-02, FE-05 | ☑ |
| R-B7 | Explain clean vs dense vs difficult handling; make external steps' invocation and failure explicit | LLD/extraction-and-provenance.md; per-page `method` field | doc review | ☑ |

### C. Background processing (25%)
| ID | Requirement | Implementation | Test | Status |
|---|---|---|---|---|
| R-C1 | Immediate ack with stable doc/job ID; statuses Queued/Processing/Ready/Failed; extraction vs indexing failure distinguishable | upload API; `extraction_status`, `indexing_status` | T-JOB-01..02 | ☑ |
| R-C2 | Indexed docs remain searchable during new processing; not searchable until indexed; no incomplete index served | retrieval filters `documents.status = READY`; chunks written then flipped atomically | T-JOB-03, T-IDX-01 | ☑ |
| R-C3 | Same bytes in the same workspace → no duplicate; same filename, different bytes → new doc | UNIQUE(client_id, sha256); filename not a key | T-DUP-01..03 | ☑ |
| R-C4 | Idempotent retry; no duplicate output | delete-then-insert of derived rows in one txn, unique (document_id, chunk_index) | T-RETRY-01 | ☑ |
| R-C5 | Bad file does not block others; demonstrate transient failure → safe retry | Celery per-job isolation; injectable fault | T-REC-01..02 | ☑ |
| R-C6 | Document persistence, retry limits, restart survival; no infinite retry | LLD/job-processing.md; `max_retries`, `acks_late` | T-REC-03 | ☑ locally; restart/crash behaviour was not tested on the EC2 host |
| R-C7 | HLD: assumptions, backlog and query signals, OCR fairness, slow-dependency behaviour, cost trade-offs | HLD/scalability.md | doc review | ◐ assumptions, signals, OCR fairness, dependency behaviour, cost and a capacity table of configured limits are present; no load test, so no measured capacity claims |

### D. Retrieval, citations (15%)
| ID | Requirement | Implementation | Test | Status |
|---|---|---|---|---|
| R-D1 | Ranked evidence from READY docs in selected client only; one doc or all | retrieval/hybrid | T-RAG-01..02 | ☑ |
| R-D2 | Separate bill-to / seller / manufacturer / GST registrant; say so if unestablished | structured party roles + prompt contract | T-RAG-05 | ◐ prompt + role-separated evidence verified with a fake LLM; on production the Meridian search returns the supplier bill and the manufacturer registration as separate evidence; a real-Gemini role-separated answer for it was not run |
| R-D3 | Find the mid-agreement clause; clause-level match plus surrounding context; not the whole doc | clause chunker + parent-section expansion | T-RAG-03 | ☑ |
| R-D4 | "Not found in the indexed documents" when unsupported | score threshold + LLM abstention | T-RAG-04 | ☑ |
| R-D5 | Conflicts/amendments shown with citations and why it matters | conflict-aware context assembly | T-RAG-06 | ◐ retrieval surfaces both clauses (E06; also on production for the Cedar claim-deadline query); the model's conflict explanation was not run in the live UI |
| R-D6 | One reusable work item; HIT vs MISS visible; scoped key, size/TTL, invalidation on index/filter/model change; never stale | Redis cache, key includes firm, client, index_version, model, filter | T-CACHE-01..04 | ☑ |
| R-D7 | Open original evidence from a citation | PDF viewer, page jump, highlight | FE-06 | ☑ |

### E. Deliverables (20%)
Live demo URL (☑ http://13.210.190.46, Amazon EC2, plain HTTP, verified 2026-12-18/19), public repo with README, `.env.example`, API contract, test instructions, `HLD/` with system diagram showing firm/client boundaries, `LLD/` with API contracts, data model, access checks, job states, retry/dedup rules, citation mapping, sequence diagram, evaluation (≥6 checks incl. repeat-query reuse and one limitation), implementation note, and disclosure of AI tools/APIs used.

### F. Five demo scenarios (PDF p3)
| # | Scenario | Planned reproducible via |
|---|---|---|
| 1 | Text + scanned invoice, rows, total, handwritten note representation | `scripts/demo_scenario_1.py`, T-INV-*, T-OCR-* |
| 2 | Buried clause (cl. 13.2) + one unanswerable query | T-RAG-03/04 |
| 3 | Upload during query, duplicate, same-name different file, corrupted file, transient retry | T-JOB-03, T-DUP-*, T-REC-* |
| 4 | ≥6 evaluation checks + cache reuse check + limitation | `evaluation/` |
| 5 | Two firms, 2+ clients in one firm; steel question differs; cross-client and cross-firm denial; one firm queries while another uploads | T-ISO-* |

## 3. Risks and dependencies

| Risk | Impact | Mitigation |
|---|---|---|
| Tesseract not installed locally | OCR untestable on this machine | Install via Docker image or Windows installer (needs user OK); OCR tests skip with explicit reason if absent, never reported as pass |
| No Docker/Postgres/Redis locally | Cannot run full stack | Need user decision (see below); tests use Postgres via testcontainers or a local install |
| Gemini key missing/quota (past quota issues on another project) | Answers can't be generated | Provider interface plus clear `LLM_UNAVAILABLE` response that still returns retrieved evidence; mocked-LLM tests labelled as mocked |
| pgvector extension availability on Render free Postgres | Vector search | Render Postgres supports pgvector; fall back path documented |
| Sentence-Transformers/torch size on free hosting RAM (512 MB) | Worker OOM | Small model (`all-MiniLM-L6-v2`, 384-d), CPU torch; hosted worker may need paid tier. Document honestly |
| Handwriting accuracy with Tesseract is poor | Missed handwritten notes | Flag low-confidence regions for review (spec allows); optional Gemini vision fallback, disclosed |
| Scope is very large | Incomplete delivery | Phased, with `PHASE_PROGRESS.md`; core vertical slice first |
| Prompt injection via documents | Data exfiltration/answer corruption | Documents passed as delimited data, no tools for the LLM, citations validated against retrieved set |

## 4. Open decisions needing the user (blocking Phase 1) (historical, all resolved)
These were the planning-time questions. They were resolved during the build: Docker Desktop and Tesseract (in the Docker image) are in use, and the user supplied a Gemini key.

1. Local runtime: install Docker Desktop, or install Postgres (+pgvector) and Redis natively? (Neither exists now.)
2. Tesseract: OK to install it (e.g. via `choco`)?
3. Gemini API key: supply a fresh `GEMINI_API_KEY` for this project (I will not reuse one from another project).
