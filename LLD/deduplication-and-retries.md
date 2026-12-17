# Deduplication and Retries

## Deduplication
- Key: `sha256(file bytes)`; constraint `UNIQUE(client_id, sha256)` on `documents` (database-enforced; verified by a test that bypasses
  the application check). Scope is the **workspace**: the same bytes in two workspaces are two independent documents.
- Upload flow per file: validate (magic bytes, size, limits) → hash → look up `(client_id, sha256)` → if found, result `duplicate`
  with `duplicate_of` and **no** new row, job or storage write; else store at `{firm}/{client}/{sha256}` (idempotent write) and insert.
  Concurrent uploads of the same bytes race on the unique constraint; the loser is reported as a duplicate.
- Same filename + different bytes ⇒ new document (filename is display metadata only). Same content, different format (PNG vs JPEG of
  the same page) ⇒ different bytes ⇒ not a duplicate, as the assignment specifies.
- A duplicate of a FAILED document is reported as a duplicate; the user retries the existing document rather than creating another.

## Retry policy
| Aspect | Rule |
|---|---|
| Max attempts | `MAX_JOB_ATTEMPTS` = 3 per stage per run, stored in the job row |
| Backoff | `5·2^(attempt-1)` s + 0–3 s jitter |
| Retryable | `TransientError` and unclassified exceptions (DB, storage, OCR engine, embedding load) |
| Not retryable | `PermanentError` (corrupt, encrypted or empty PDF, unreadable image, page limit, OCR engine failure, firm OCR saturated beyond `OCR_MAX_DEFER`) → FAILED at once |
| Worker death | lease expiry → sweeper; counts as an attempt; at the limit → FAILED `worker_lost` |
| OCR throttling | deferral, **not** an attempt (bounded by `OCR_MAX_DEFER`) |
| Manual | `POST /documents/{id}/retry` on FAILED documents only |

## Idempotency guarantees
1. Duplicate message ⇒ claim finds job not QUEUED ⇒ no-op.
2. Re-running a stage ⇒ delete-then-insert of all derived rows in one transaction; unique `(document_id, chunk_index)` and `(document_id, page)`.
3. READY flip and `index_version` bump share one transaction, so a reader never sees searchable-but-unversioned data.
4. Upload enqueue failure never loses the document (it exists in Postgres as QUEUED).
