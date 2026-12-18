# Final Submission Summary

| Item | Value |
|---|---|
| Repository URL | https://github.com/aman15jain/Practice-Desk |
| Commit SHA | `fcd730335d7d09ef13bc1a7a68423ede3a312ea7` (code deployed on the EC2 host, verified 2026-12-18). Commits after it change documentation only; the first commit was `5938caf90429044dbcdb813f125ac7e5ee042d07` |
| Deployed URL | http://13.210.190.46 (Amazon EC2, ap-southeast-2; plain HTTP, no domain/TLS; API health: http://13.210.190.46/api/health) |
| Demo credentials (deployed) | Throwaway demo account given in the submission form; anyone can also self-register a firm at `/register` (registration is open) |
| Local demo credentials | `owner.a@demo.example.com` / `DemoPass#2026` (local seed only; others in README §19) |

## Completed
Phases 0–12 of the plan: foundation, auth/tenancy, upload/dedup, extraction + OCR with provenance, Celery processing with recovery,
indexing + hybrid retrieval, cited chat + cache, React UI, evaluation harness, full HLD/LLD, README, Render config, checklist.

## Incomplete / not verified
- Deployment is a single EC2 host over plain HTTP (no TLS/domain); Render blueprint (`render.yaml`) was never run.
- Gemini availability is outside our control: the call retries transient errors and falls back to a second model, but if both are overloaded the answer degrades to retrieved evidence only (`llm_status=unavailable`).
- Not load-tested; not tested from multiple networks; Sydney host to Frankfurt (Supabase) adds latency (document viewer takes several seconds).
- Handwritten annotations are detected and flagged but not fully transcribed; no Postgres RLS, reranking, rate limiting or token revocation.
- HTTPS is not configured.
- The 50-PDF-per-workspace limit was only tested with a lowered cap.
- The Cedar claim-deadline conflict explanation was not run in the live UI, and the three Gemini scenario questions were not all run on production.
- Production restart/crash behaviour was not tested; a fresh-clone setup and Playwright e2e were not run in the final audit.

## Test results (local Docker stack unless marked production; see `evaluation/evaluation-results.md`)
| Suite | Result |
|---|---|
| Backend pytest | **106 passed, 1 skipped**, full suite run 2026-12-19 locally (S3 test needs an endpoint; passed vs an emulator via `scripts/s3_selfcheck.sh` earlier) |
| Frontend Vitest | 11 passed (2026-12-18; 3 added for the invitation-link parser) |
| Playwright e2e | 5 passed on 2026-12-17; not re-run since, never run against production |
| Evaluation harness | 13 / 13 passed on 2026-12-17 (real Gemini configured, including E09); not re-run in the final audit |
| **Production** scripted API run (public URL, 2026-12-19) | 61 checks: isolation matrix, invitations, dedup, corrupt file, cache stale-prevention, chat isolation, scenario evidence searches, one real Gemini answer. 60 passed first time; the one miss was a test-script omission that passed when retried. Test data removed afterwards |
| **Production** `scripts.remote_smoke` | passed on 2026-12-18 (first deploy and after the final redeploy) |
| Frontend production build / Docker image | succeeded |
| `docker compose config` (default and `full` profile) | valid |
