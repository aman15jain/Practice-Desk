# Failure Handling

## Principles
1. **Postgres is the source of truth for processing.** Redis loses nothing that cannot be recovered from job rows.
2. **A bad file never blocks other files.** Each document is an independent job; failures are recorded per document.
3. **Retries are bounded and visible.** `attempt`/`max_attempts` (default 3) are DB columns, not Celery state.
4. **Idempotent writes.** Re-running a stage replaces derived rows inside one transaction; there are no partial outputs.
5. **Honest degraded modes.** Missing LLM, unreadable regions and mismatched totals are reported, not papered over.

## Job state machine (per stage: `extraction`, `indexing`)
`QUEUED → PROCESSING → READY` · transient error with attempts left → `QUEUED` (exponential backoff) · permanent error or
attempts exhausted → `FAILED` · `FAILED → QUEUED` only via an authorised `POST /documents/{id}/retry`.
Document status is derived from the two stages, and `error_stage`/`error_code`/`error_message` tell the user whether
extraction or indexing failed.

## Failure matrix
| Failure | Detection | Result |
|---|---|---|
| Corrupt/unsupported file | extraction raises a permanent error (e.g. `corrupt_pdf`) | FAILED immediately, clear message, no retries burned, siblings unaffected (E12) |
| Transient error (DB blip, storage timeout, OCR hiccup) | non-permanent exception | re-queued with backoff, `attempt+1`; on success no duplicate output (`test_transient_failure_then_safe_retry…`) |
| Retries exhausted | `attempt >= max_attempts` | FAILED with the last error; user can Retry explicitly |
| Worker killed mid-job | `lease_expires_at` passes while PROCESSING | Celery-beat sweeper (every 60 s) re-queues, or fails with `worker_lost` after the limit; `acks_late` + `reject_on_worker_lost` redeliver |
| Duplicate/redelivered message | job claim uses `SELECT … FOR UPDATE SKIP LOCKED` and state check | no-op (`test_duplicate_delivery_of_same_message_is_a_noop`) |
| Lost message / Redis flushed / enqueue error | QUEUED rows older than 3 min | sweeper re-dispatches (`test_lost_queue_message_is_recovered_by_sweeper`) |
| Firm over its OCR slot limit | slot acquisition fails | deferred with countdown, not failed |
| LLM unavailable/slow/invalid | exception/timeout/validation, after bounded retries and a fallback model (60 s budget) | `llm_status` = unavailable/invalid_output, evidence returned |
| Redis cache error | `RedisError` | cache bypassed (fail open) |
| App restart | state is in Postgres | in-flight leases expire and are recovered |

## Fault injection (for demos and tests)
With `ENABLE_FAULT_INJECTION=true`, `POST /api/jobs/debug/fault` sets a Redis key `pd:fault:{document}:{stage}` that makes the next
N attempts raise a transient error — this is how the transient-failure → retry → success scenario is demonstrated on the live
stack. The endpoint does not exist (404) when the flag is false; keep it false in production.

## Extraction-level failures are data, not exceptions
Low-confidence OCR regions, orientation/skew corrections, invalid identifiers and arithmetic mismatches are stored as
`extraction_warnings` with severity, message, page and bbox, and shown in the document inspector.
