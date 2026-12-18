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
- Handwriting transcription; Postgres RLS; reranking; rate limiting; token revocation.

## Test results (executed locally on the Docker stack; see `evaluation/evaluation-results.md`)
| Suite | Result |
|---|---|
| Backend pytest | 100 passed, 1 skipped at the last full run; 6 LLM retry/fallback tests (`tests/test_llm_retry.py`) added afterwards and passed on their own, full suite not re-run since (S3 test needs an endpoint; passes vs emulator via `scripts/s3_selfcheck.sh`) |
| Frontend Vitest | 11 passed (3 added for the invitation-link parser) |
| Playwright e2e | 5 passed |
| Evaluation harness | 13 / 13 passed (run with real Gemini configured, including E09) |
| Frontend production build / Docker image | succeeded |
| `docker compose config` (default and `full` profile) | valid |
