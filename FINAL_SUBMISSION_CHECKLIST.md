# Final Submission Checklist

Legend: ✅ done and verified · 🟡 done with a stated caveat · ⛔ not done (reason given). Evidence is a file or an executed check.

## Assignment-mandated deliverables
| Requirement | Status | Evidence / note |
|---|---|---|
| Working deployed application URL | ⛔ | Not deployed: no hosting credentials. `render.yaml` + `DEPLOYMENT.md` prepared. **No URL exists; do not invent one.** |
| Public GitHub repository readiness | 🟡 | `.gitignore` excludes `.env`, `node_modules`, caches; **no git add/commit/push was run** (instruction). User must create the repo, commit, push |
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

## Pre-push actions for the user
1. `git status` review; confirm `.env` is not listed. 2. Optional secret scan (e.g. `gitleaks detect`). 3. Create the public repo, `git add`, `git commit`, `git push`.
4. Record the commit SHA. 5. Set `GEMINI_API_KEY` locally and re-run `make eval` to verify E09 with a real model. 6. Deploy (DEPLOYMENT.md) and fill the placeholders in `SUBMISSION_SUMMARY.md`.
