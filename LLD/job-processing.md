# Job Processing

## Entities
`documents(extraction_status, indexing_status, error_stage, error_code, error_message, extraction_meta)` and
`processing_jobs(document_id, firm_id, client_id, stage, status, attempt, max_attempts, deferrals, lease_expires_at, error_class,
error_message, started_at, finished_at)`. One job row per stage per run; a retry creates a new row.

## Sequence
```
POST /upload ─► store bytes (content-addressed) ─► INSERT document(QUEUED) + job(extraction,QUEUED) ─► COMMIT ─► send(task, [doc_id], queue)
                                                                                                         │ (enqueue failure is swallowed: sweeper recovers)
worker: extract_document(doc_id)
  claim:  SELECT job … FOR UPDATE SKIP LOCKED; skip unless QUEUED          → duplicate delivery = no-op
          set PROCESSING, attempt+=1, lease_expires_at = now + JOB_LEASE_SECONDS
  plan:   analyze() routes each page native|ocr; if any OCR page and task not on OCR queue → reroute to extract_ocr
  OCR?    acquire per-firm slot (Redis, TTL=lease); none free → job back to QUEUED, deferrals+=1, resend countdown 10 s
  run:    extract() → persist fields/items/pages/warnings (delete-then-insert, one txn) → extraction READY + job READY → enqueue indexing
  error:  PermanentError → FAILED (no retry) · other → attempt<max ? QUEUED + backoff(5·2^(n-1)+jitter s) : FAILED
worker: index_document(doc_id) — same claim/lease/error handling; chunk → embed → write; READY + index_version += 1 in one txn
```
Queues: `extract_native`, `extract_ocr` (images and scanned PDFs), `index`. Celery settings: `acks_late`, `reject_on_worker_lost`,
prefetch 1, so a killed worker's message is redelivered; correctness does not depend on that because of the DB lease.

## Document status (derived)
FAILED if either stage FAILED; else READY if both READY; else PROCESSING if either is PROCESSING; else QUEUED.
`error_stage` identifies which stage failed. Documents are searchable **only** when READY.

## Sweeper (`sweep_stale_jobs`, Celery beat, every 60 s)
1. PROCESSING jobs with `lease_expires_at < now` → attempts left: back to QUEUED (`worker_lost`) and re-dispatched; none left: FAILED.
2. Documents whose stage is QUEUED but untouched for 3 minutes → re-dispatched (covers lost messages / Redis flush / failed enqueue).

## Retry API
`POST /documents/{id}/retry` (FAILED only, authorised): resets the failed stage to QUEUED, clears the error, inserts a new job with a fresh attempt
budget, dispatches. Idempotent because derived rows are replaced, never appended. Extraction retry re-runs indexing too.

## Fault injection
Redis key `pd:fault:{doc}:{stage}` = N makes the next N attempts raise `TransientError` (only if `ENABLE_FAULT_INJECTION`).

## Tests
`test_jobs_recovery.py` (13): transitions, attempt counting, damaged PDF isolation, transient retry without duplicates, bounded retries then explicit retry,
extraction-vs-indexing failure, idempotent reprocessing, duplicate delivery, dead worker, lost message, per-firm OCR slots, searchable-while-processing.
