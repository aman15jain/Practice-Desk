# Storage and Indexing

## Stores and what lives where
| Store | Contents | Notes |
|---|---|---|
| Object storage (`StorageBackend`: local volume or S3-compatible) | original uploads, key `{firm_id}/{client_id}/{sha256}` | content-addressed, written atomically (temp file + rename locally); DB holds only the key |
| Postgres | users/tenancy, documents, job rows, pages, extracted fields/line items/warnings, chunks, embeddings (`vector(384)`), chat, citations, evaluation results | single source of truth for processing state |
| Redis | Celery messages, per-firm OCR slot counters, retrieval cache, hit/miss counters | nothing here is the only copy of anything important |

Render has an ephemeral disk, so production **must** use `STORAGE_BACKEND=s3` (any S3-compatible bucket).

## Indexing pipeline
1. **Extraction stage** (queue `extract_native` or `extract_ocr`): per-page routing — native text if the page has ≥ 40
   characters of embedded text, otherwise OCR. Persists pages (text, lines, tables), fields, line items, warnings, each with
   page + bbox + method + confidence. Replaces any prior rows for the document in one transaction.
2. **Indexing stage** (queue `index`, enqueued when extraction commits): chunk → embed → write chunks + vectors → in the **same
   transaction** set `indexing_status=READY` and increment `client_workspaces.index_version`.
3. A document is searchable only when its status is READY. Retrieval filters on it, so a half-written index is never served,
   and documents indexed earlier remain searchable while new ones process.

## Chunking (clause-aware, `services/retrieval/chunker.py`)
- Structure detection: numbered sections and clauses (`13.`, `13.2`), short title-like headings, tables, and per-document
  summary chunks. Page headers/footers are stripped **only in page margins** so repeated clause headings are preserved.
- Chunk kinds: `section` (parent, context only, **not embedded**), `clause`, `table`, `summary`, `text`.
- Each embedded chunk carries its `section_path` ("Vendor Service Agreement > 13. Schedule C > 13.2 Operative requirement"),
  page number and bbox, and the section path is prepended to the embedded text so the heading is part of the semantics.
- Invoices: a summary chunk (parties by role, totals, mismatches) plus a table chunk per page of rows, so numbers are findable.
- Registration documents: a summary chunk of the registrant fields.

## Embeddings and indices
`sentence-transformers/all-MiniLM-L6-v2` (384-d, L2-normalised), baked into the image (no network at runtime). HNSW index with
cosine ops on `document_embeddings.embedding`; B-tree indexes on `client_id`/`document_id`. Embedding `model_id` is stored, so a
future model can coexist and be filtered. Lexical side: BM25Plus computed in-process over the workspace's candidate chunks.

## Idempotency
Chunks are unique on `(document_id, chunk_index)`; re-indexing deletes and re-inserts in one transaction (tested:
`test_reprocessing_is_idempotent_no_duplicate_chunks_or_vectors`).
