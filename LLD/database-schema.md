# Database Schema

Conventions: UUID PKs (`gen_random_uuid()`), `created_at`/`updated_at` timestamptz, snake_case. "T" = tenant column present.

## Identity and tenancy
| Table | Key columns | Constraints |
|---|---|---|
| users | id, email (lower-cased by the API), password_hash (argon2), full_name, is_active | UNIQUE index on email |
| firms | id, name, created_by | |
| firm_memberships | id, firm_id, user_id, role ∈ owner/admin/accountant | UNIQUE(firm_id,user_id) |
| client_workspaces | id, firm_id, name, contact_email, notes, index_version int default 0 | UNIQUE(id,firm_id); UNIQUE(firm_id,name) |
| invitations | id, firm_id, client_id (nullable), email, role, token_hash (UNIQUE, sha256), expires_at, accepted_at, invited_by | |
| client_memberships | id, client_id, firm_id, user_id, role ∈ accountant/client_user | UNIQUE(client_id,user_id); FK(client_id,firm_id)→client_workspaces(id,firm_id) |
| invitations | id, firm_id, client_id?, email, role, token_hash, expires_at, accepted_at | token stored hashed |

## Documents and processing
| Table | Key columns | Constraints / indexes |
|---|---|---|
| documents | id, firm_id, client_id, original_filename, content_type, size_bytes, sha256, storage_key, page_count, doc_type, extraction_status, indexing_status, extraction_meta (jsonb), error_stage, error_code, error_message, uploaded_by, ready_at | **UNIQUE(client_id, sha256)**; FK(client_id,firm_id); idx(client_id, indexing_status) |
| processing_jobs | id, document_id, firm_id, client_id, stage ∈ extraction/indexing, status, attempt, max_attempts, deferrals, error_class, error_message, started_at, finished_at, lease_expires_at | idx(status, lease_expires_at) for the sweeper; status is a derived property of the two stage columns |
| document_pages | id, document_id, page_no (1-based), method ∈ native/ocr, text, width, height, ocr_confidence, needs_review, lines (jsonb), tables (jsonb) | UNIQUE(document_id,page_no) |
| extracted_fields | id, document_id, page_no, name, value (nullable), value_type, confidence, method, bbox (jsonb), source_text, needs_review | idx(document_id) |
| invoice_line_items | id, document_id, page_no, row_index, sku, description, quantity, unit, unit_price, amount (all nullable), extra (jsonb: hsn, tax rate, …), bbox, source_text, needs_review | UNIQUE(document_id,row_index) |
| extraction_warnings | id, document_id, page_no, code (TOTAL_MISMATCH, LOW_CONFIDENCE_OCR, GSTIN_FORMAT_INVALID, …), severity, message, bbox, source_text, detail (jsonb) | idx(document_id) |

## Retrieval
| Table | Key columns | Constraints / indexes |
|---|---|---|
| document_chunks | id, document_id, firm_id, client_id, chunk_index, kind ∈ section/clause/table/summary/text, page_no, end_page_no, section_path, parent_chunk_id, text, bbox, needs_review, token_count | UNIQUE(document_id,chunk_index); idx(client_id, kind). Lexical search is BM25 computed in the application (no tsvector/GIN) |
| document_embeddings | chunk_id PK/FK, model_id, dim, embedding vector(384) | HNSW index (`vector_cosine_ops`); model/dim recorded per row |

Note: chunks and embeddings for a document are written in the same transaction as the `indexing_status → READY` flip and the `client_workspaces.index_version` increment.

## Chat and evaluation
| Table | Key columns |
|---|---|
| chat_sessions | id, firm_id, client_id, user_id, title, document_id (nullable filter), created_at, updated_at |
| chat_messages | id, session_id, client_id, role, content, payload (jsonb: cache, llm_status, conflicts, …), created_at |
| citations | id, message_id, client_id, document_id, chunk_id, label, page_no, bbox, quote, context, section_path |
| evaluation_results | id, test_id, input, expected, observed, passed, notes, run_at |

## Row-level security
**Not implemented.** Tenant isolation is enforced by `AccessService`, `client_id`/`firm_id` filters on every query and composite foreign keys. Postgres RLS (`SET LOCAL app.firm_id` + policies) is the documented next defence-in-depth step.

## Decisions
- Composite FKs `(client_id, firm_id)` make a document's firm always agree with its client's firm.
- Nullable numeric columns express "missing" distinct from 0.
- Embedding dimension is fixed per migration (384). Changing the model requires a re-index migration; `model_id` lets old and new vectors coexist and be filtered.
- Originals live in object storage; DB stores only `storage_key`.
