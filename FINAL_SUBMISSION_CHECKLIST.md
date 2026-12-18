# Final Submission Checklist

Legend: ✅ done and verified · 🟡 done with a stated caveat · ⛔ not done (reason given). Evidence is a file or an executed check.

## Assignment-mandated deliverables
| Requirement | Status | Evidence / note |
|---|---|---|
| Working deployed application URL | ✅ | http://13.210.190.46 (Amazon EC2 c7i-flex.large, Ubuntu 24.04, Docker Compose: nginx+SPA, api, Celery worker, Redis; Supabase Postgres + Storage). Verified 2026-12-18: `/api/health` ok, frontend 200, `scripts.remote_smoke` PASS through nginx; re-verified in the final audit (2026-12-19) with a scripted run of 61 API checks on the public URL. **HTTP only (no HTTPS)**; open registration; not load- or multi-network-tested; restart behaviour not tested |
| Public GitHub repository | ✅ | https://github.com/aman15jain/Practice-Desk (public, owner aman15jain, branch `main`). Initial commit `5938caf90429044dbcdb813f125ac7e5ee042d07`; latest pushed commit at the time of the audit `c45f5cb5549982b9894fb40ac3ce8680d61696de` (documentation corrections after it still need a commit by the owner, and the submitted SHA must then be re-read with `git rev-parse HEAD`). Remote verified anonymously (public, `main`). Assignment PDF/fixtures excluded from the repo; place fixtures in `fixtures/` to run seed/tests |
| Full source code | ✅ | `backend/`, `frontend/` |
| Dependency and setup instructions | 🟡 | `README.md` §7–16, `backend/requirements.txt`, `frontend/package.json` + lockfile. A fresh-clone setup was **not run** in the final audit |
| Configuration example without secrets | ✅ | `.env.example` (placeholders only). Secret scan: see below |
| README | ✅ | all 23 requested sections |
| API / output contract | ✅ | `LLD/api-contracts.md`, extraction contract with provenance, JSON export endpoints; FastAPI's OpenAPI UI (`/docs`) exists on the API container but is not exposed on the public EC2 URL |
| Test instructions | ✅ | `README.md` §17 |
| Local run commands | ✅ | `README.md` §8, `Makefile` |
| Top-level `HLD/` | ✅ | README, system-architecture, architecture-diagram.mmd, scalability, security-and-tenancy, storage-and-indexing, failure-handling |
| Top-level `LLD/` | ✅ | README, database-schema, api-contracts, authentication-and-authorization, job-processing, deduplication-and-retries, extraction-and-provenance, rag-and-retrieval, citation-mapping, cache-design, upload-to-search-sequence.mmd |
| HLD / LLD diagrams | ✅ | `HLD/architecture-diagram.mmd`, `LLD/upload-to-search-sequence.mmd` (Mermaid) |
| Evidence and evaluation | ✅ | `evaluation/evaluation-results.md` (generated on 2026-12-17 from a local live-stack run with real Gemini; not re-run in the final audit) |
| ≥ 6 repeatable checks incl. repeat-query reuse | ✅ | 13 checks, `scripts/run_evaluation.py`; E07 = cache MISS→HIT |
| Implementation notes | ✅ | `evaluation/implementation-notes.md` |
| Known limitations | ✅ | README §21, implementation-notes.md |
| Demo credentials | 🟡 | Local seed accounts (README §19). The deployed site has no seeded accounts: registration is open, and a throwaway demo login goes only in the private submission form |
| No secrets in repository | ✅ | Final audit scan: the secret values in the local `.env` were searched for in all tracked files and the whole git history, with no matches. `.env.example` has placeholders only; compose contains a dev-only default JWT secret and DB password for local use (documented). Re-scan after any new commit |

## Functional requirements (see `REQUIREMENTS.md` matrix for the full list)
| Area | Status | Note |
|---|---|---|
| Multi-tenant auth, firms, clients, roles, invitations | ✅ | tests + E10; no RLS (stated) |
| Upload, validation, dedup, immediate ack | ✅ | `test_upload_dedup.py`, E11 |
| Async processing, status, bounded retry, recovery, fairness | ✅ | `test_jobs_recovery.py`, E12 |
| Text + OCR extraction, tables, totals, provenance, warnings | ✅ | `test_extraction.py`, E01–E05 |
| Handwriting | 🟡 | detected and flagged, not transcribed |
| 50 PDFs per workspace | 🟡 | cap enforced and unit-tested with a lowered limit; a full 50-PDF workspace was not loaded |
| Hybrid retrieval, clause finding, conflicts, abstention | ✅ | E06, E08, E13 |
| Cache with HIT/MISS and correct invalidation | ✅ | E07, tests |
| Evidence-cited chat | 🟡 | tested with a labelled fake LLM in unit tests; real Gemini verified (E09 locally on 2026-12-17; cited answers on production). **Not all three scenario questions were run on production, and the Cedar claim-deadline conflict explanation was not run in the live UI.** Retries + fallback model added after repeated Gemini 503s; a fallback taking over on EC2 was not observed |
| UI: all required screens, PDF viewer with highlights | 🟡 | Playwright e2e passed locally on 2026-12-17 and was not re-run; not run against production. The PDF viewer rendered on production in a headless browser check |
| Docker/Compose | ✅ | `docker compose config` valid; images build; stack run |
| Render configuration | 🟡 | written, **never run** (EC2 was used instead) |
| HTTPS | ⛔ | not configured; the demo is plain HTTP |
| Production restart/crash behaviour | 🟡 | containers are `restart: unless-stopped`; the host was not rebooted and a crash was not simulated on EC2 |

## Final audit (2026-12-19): READY WITH LIMITATIONS
Backend `pytest` 106 passed, 1 skipped (local); frontend Vitest 11 passed (local); 61 scripted API checks on the public URL passed (one test-script omission retried). Not run: Playwright e2e, a fresh-clone setup, a 50-PDF workspace, an EC2 restart, the Cedar conflict explanation in the live UI, all three Gemini scenarios on production.

## Remaining actions for the user
1. Review and commit the documentation corrections, push, and confirm `git rev-parse HEAD` equals `origin/main`.
2. Put the repository URL, that exact commit SHA, `http://13.210.190.46` and a throwaway demo login (private form only) into the submission form.
3. Click through the live app once in a fresh browser: register, upload, open a citation, switch clients, and ask the Cedar claim-deadline question.
4. Keep the EC2 instance running, and update the SSH security-group rule when your IP changes.
