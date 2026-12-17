# Final Submission Summary

| Item | Value |
|---|---|
| Repository URL | `<TO BE FILLED: public GitHub URL>` |
| Commit SHA | `<TO BE FILLED after your commit/push>` |
| Deployed URL | `<NOT DEPLOYED: no hosting credentials were available>` |
| Demo credentials (deployed) | `<none: no deployment>` |
| Local demo credentials | `owner.a@demo.example.com` / `DemoPass#2026` (local seed only; others in README §19) |

## Completed
Phases 0–12 of the plan: foundation, auth/tenancy, upload/dedup, extraction + OCR with provenance, Celery processing with recovery,
indexing + hybrid retrieval, cited chat + cache, React UI, evaluation harness, full HLD/LLD, README, Render config, checklist.

## Incomplete / not verified
- Deployment (credentials), live URL.
- Real Gemini generation (no API key); the failure/degraded path and the citation validation are tested.
- Handwriting transcription; Postgres RLS; reranking; rate limiting; token revocation.

## Test results (executed locally on the Docker stack; see `evaluation/evaluation-results.md`)
| Suite | Result |
|---|---|
| Backend pytest | 100 passed, 1 skipped (S3 test needs an endpoint; passes vs emulator via `scripts/s3_selfcheck.sh`) |
| Frontend Vitest | 8 passed |
| Playwright e2e | 5 passed |
| Evaluation harness | 13 / 13 passed (Gemini not configured) |
| Frontend production build / Docker image | succeeded |
| `docker compose config` (default and `full` profile) | valid |
