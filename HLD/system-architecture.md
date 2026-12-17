# System Architecture

Diagram: [architecture-diagram.mmd](architecture-diagram.mmd)

## Components and responsibilities
| Component | Responsibility | Scales by |
|---|---|---|
| React SPA | Auth, client switcher, upload, status polling, inspector, chat, PDF evidence viewer. Holds no secrets; all authorization decisions are the server's. | CDN / static |
| FastAPI | Authn (JWT), authz (`AccessService`), validation, upload acknowledgement, retrieval and chat orchestration. Never runs OCR or embedding inline. | replicas (stateless) |
| Redis | Celery broker, per-firm OCR semaphore, query cache. Holds no source of truth. | single node → managed |
| Celery workers | Extraction (native/OCR), invoice parsing, chunking, embedding, indexing. Separate queues per cost class. | worker count per queue |
| PostgreSQL + pgvector | All metadata, job state, extracted data, chunks, vectors, chat. Source of truth for status. | vertical, then read replicas / partition by firm |
| Object storage | Original files (immutable, content-addressed). | effectively unbounded |
| Gemini | Generates the answer from supplied evidence only. | provider quota |

## Boundaries
- **Firm boundary:** every tenant table carries `firm_id`; composite FKs prevent cross-firm references (Postgres RLS is not implemented; see security-and-tenancy.md).
- **Client boundary:** every document/chunk/chat/job carries `client_id`; routes resolve the client through `AccessService` against the caller's memberships. Retrieval SQL always includes `client_id = :cid AND status = 'READY'`.
- **Cache boundary:** the key embeds firm, client and index version; authorization runs before lookup.

## Flows
1. **Upload:** auth → access check → validate type/size/page limit → SHA-256 → dedup lookup → store → insert document + job (one txn) → enqueue → return `202 {document_id, job_id, status: QUEUED}`.
2. **Process:** worker marks PROCESSING → per-page route (native vs OCR) → transcription, fields, tables, warnings written transactionally → `extraction_status=READY` → index task: chunk, embed, insert chunks+vectors, bump `index_version`, set `indexing_status=READY` in one transaction.
3. **Ask:** auth → access → normalise query → cache lookup → (miss) hybrid retrieve over READY chunks → expand parent context → Gemini → validate citations → persist message + citations → return answer with `cache` indicator.
4. **Cite:** citation → `GET /api/documents/{id}/file` (authorised) → viewer opens page N and overlays bbox.

Scale assumptions, backlog signals and capacity planning: `scalability.md`. Failure behaviour: `failure-handling.md`.
