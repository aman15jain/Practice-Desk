# Final Submission Checklist

Legend: ✅ done and verified · 🟡 done with a stated caveat · ⛔ not done (reason given). Evidence is a file or an executed check.

## Assignment-mandated deliverables
| Requirement | Status | Evidence / note |
|---|---|---|
| Working deployed application URL | ✅ | http://13.210.190.46 (Amazon EC2 c7i-flex.large, Ubuntu 24.04, Docker Compose: nginx+SPA, api, Celery worker, Redis; Supabase Postgres + Storage). Verified 2026-12-18: `/api/health` ok, frontend 200, `scripts.remote_smoke` PASS through nginx. HTTP only (no TLS); not load- or multi-network-tested |
| Public GitHub repository | ✅ | https://github.com/aman15jain/Practice-Desk (public, owner aman15jain, branch `main`). Initial commit `5938caf90429044dbcdb813f125ac7e5ee042d07`. Remote verified anonymously. Assignment PDF/fixtures excluded from the repo; place fixtures in `fixtures/` to run seed/tests |
| Full source code | ✅ | `backend/`, `frontend/` |
| Dependency and setup instructions | ✅ | `README.md` §7–16, `backend/requirements.txt`, `frontend/package.json` + lockfile |
| Configuration example without secrets | ✅ | `.env.example` (placeholders only). Secret scan: see below |
| README | ✅ | all 23 requested sections |
| API / output contract | ✅ | `LLD/api-contracts.md`, OpenAPI `/docs`, extraction contract with provenance |
| Test instructions | ✅ | `README.md` §17 |
| Local run commands | ✅ | `README.md` §8, `Makefile` |
| Top-level `HLD/` | ✅ | README, system-architecture, architecture-diagram.mmd, scalability, security-and-tenancy, storage-and-indexing, failure-handling |
| Top-level `LLD/` | ✅ | README, database-schema, api-contracts, authentication-and-authorization, job-processing, deduplication-and-retries, extraction-and-provenance, rag-and-retrieval, citation-mapping, cache-design, upload-to-search-sequence.mmd |
| HLD / LLD diagrams | ✅ | `HLD/architecture-diagram.mmd`, `LLD/upload-to-search-sequence.mmd` (Mermaid) |
| Evidence and evaluation | ✅ | `evaluation/evaluation-results.md` (generated from a live run) |
| ≥ 6 repeatable checks incl. repeat-query reuse | ✅ | 13 checks, `scripts/run_evaluation.py`; E07 = cache MISS→HIT |
| Implementation notes | ✅ | `evaluation/implementation-notes.md` |
| Known limitations | ✅ | README §21, implementation-notes.md |
| Demo credentials | 🟡 | Local seed accounts (README §19). None for a public deployment because none exists |
| No secrets in repository | 🟡 | `.env.example` placeholders only; compose contains a dev-only default JWT secret and DB password for local use (documented). Re-run a scan before pushing |

## Functional requirements (see `REQUIREMENTS.md` matrix for the full list)
| Area | Status | Note |
|---|---|---|
| Multi-tenant auth, firms, clients, roles, invitations | ✅ | tests + E10; no RLS (stated) |
| Upload, validation, dedup, immediate ack | ✅ | `test_upload_dedup.py`, E11 |
| Async processing, status, bounded retry, recovery, fairness | ✅ | `test_jobs_recovery.py`, E12 |
| Text + OCR extraction, tables, totals, provenance, warnings | ✅ | `test_extraction.py`, E01–E05 |
| Handwriting | 🟡 | detected and flagged, not transcribed |
| Hybrid retrieval, clause finding, conflicts, abstention | ✅ | E06, E08, E13 |
| Cache with HIT/MISS and correct invalidation | ✅ | E07, tests |
| Evidence-cited chat | 🟡 | full pipeline tested with a labelled fake LLM; **real Gemini not exercised (no key)** |
| UI: all required screens, PDF viewer with highlights | ✅ | Playwright e2e |
| Docker/Compose | ✅ | `docker compose config` valid; images build; stack run |
| Render configuration | 🟡 | written, **unverified on Render** |

## Remaining actions for the user
1. Optional secret scan (e.g. `gitleaks detect`). 2. Set `GEMINI_API_KEY` locally and re-run `make eval` to verify E09 with a real model. 3. Deploy (DEPLOYMENT.md) and fill the deployed-URL placeholder in `SUBMISSION_SUMMARY.md`.
