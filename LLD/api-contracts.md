# API Contracts

Base URL: `{API}/api`. JSON unless stated. Auth: `Authorization: Bearer <jwt>` on everything except `register`, `login`, `health`.
Interactive schema: `GET /docs` (OpenAPI). Error envelope for every non-2xx: `{"error": {"code": "...", "message": "..."}}`
(validation errors: HTTP 422 with `detail`). Authorization failures: 401 unauthenticated, 403 forbidden (same-firm, not assigned
or insufficient role), 404 (other firm/workspace, or not found).

## Auth
| Method & path | Body → Response |
|---|---|
| `POST /auth/register` | `{email, password(≥10), full_name, firm_name? \| invite_token?}` → 201 `{access_token, token_type, expires_in}` |
| `POST /auth/login` | `{email, password}` → `TokenOut`; 401 on bad credentials |
| `GET /auth/me` | → `{user, firms:[{firm,role}], clients:[{id,firm_id,firm_name,name,role}]}` (everything the caller may access) |
| `POST /auth/logout` | 204 (stateless; client discards token) |
| `POST /auth/accept-invitation` | `{token}` → 204 (existing user joins) |

## Firms, members, invitations (manager = owner/admin)
| | |
|---|---|
| `POST /firms` `{name}` | create an additional firm → 201 |
| `GET /firms/{id}` · `GET /firms/{id}/members` | members with roles |
| `POST /firms/{id}/invitations` `{email, role: admin\|accountant\|client_user, client_id?}` | → `{id,email,role,client_id,expires_at,token}`; token returned once; `client_user` requires `client_id`, firm roles forbid it; only the owner may invite admins |
| `PATCH /members/{id}` `{role: admin\|accountant}` · `DELETE /members/{id}` | owner is immutable |

## Clients (workspaces)
| | |
|---|---|
| `GET /clients` | accessible clients with role and document counters |
| `POST /clients` `{firm_id,name,contact_email?,notes?}` | manager only → 201 |
| `GET/PATCH /clients/{id}` | detail / update (manager) |
| `GET/POST /clients/{id}/members` · `DELETE /clients/{id}/members/{mid}` | assign an existing firm accountant, or add/invite a client user (POST returns `ClientMemberOut` or `InviteOut`) |
| `GET /clients/{id}/stats` · `GET /dashboard` | counts + recent activity (dashboard = across accessible clients) |

## Documents
| | |
|---|---|
| `POST /clients/{id}/documents/upload` multipart `files[]` | **202** `{results:[{filename, result: accepted\|duplicate\|rejected, document_id?, job_id?, status?, duplicate_of?, message?, code?}]}`; all-rejected → 422 with the same body. Returns before any processing |
| `GET /clients/{id}/documents?status=&q=&limit=&offset=` | `{items:[DocumentOut], total, limit, offset}` |
| `GET /documents/{id}` | `DocumentOut`: `status` (QUEUED\|PROCESSING\|READY\|FAILED), `extraction_status`, `indexing_status`, `error_stage/code/message`, `page_count`, `doc_type`, `sha256` |
| `GET /documents/{id}/file` | original bytes, correct media type |
| `GET /documents/{id}/extraction` | extraction contract below |
| `POST /documents/{id}/retry` | 202; only FAILED documents (else 409 `not_failed`) |
| `GET /jobs/{id}` · `GET /clients/{id}/jobs` | job rows: stage, status, attempt/max_attempts, error_class/message, timestamps |
| `GET /exports/documents/{id}` · `GET /exports/clients/{id}` | JSON download of the extraction(s) |

### Extraction contract (`GET /documents/{id}/extraction`)
```json
{ "document_id": "…", "filename": "…", "status": "READY", "doc_type": "invoice|credit_note|register|agreement|registration|…",
  "page_count": 2, "currency": "INR",
  "fields":  [{"name":"invoice_number","value":"CT-205","value_type":"string",
               "provenance":{"document_id":"…","page":1,"bbox":[x0,y0,x1,y1],"source_text":"…","method":"native|ocr|derived","confidence":0.93,"needs_review":false}}],
  "line_items": [{"row_index":0,"sku":"CT-001","description":"…","quantity":"10","unit":"EA","unit_price":"353.00","amount":"3530.00","extra":{"hsn":"4407","tax_rate":"18%"},"provenance":{…}}],
  "totals": {"rows_sum":"…","printed_subtotal":"…","tax_total":"…","printed_total":"…","computed_total":"…","total_diff":"…","reconciled":true},
  "warnings": [{"code":"TOTAL_MISMATCH","severity":"error","message":"…","detail":{…},"provenance":{…}}],
  "pages": [{"page":1,"method":"ocr","width":595.3,"height":841.9,"ocr_confidence":92.5,"needs_review":false,"text":"…","lines":[…],"tables":[…]}] }
```
Money is a decimal **string**; absent values are `null` (never 0). `bbox` is in the page's own units (`pages[].width/height`).
Warning codes: `TOTAL_MISMATCH`, `ROW_ARITHMETIC_MISMATCH`, `LOW_CONFIDENCE_OCR`, `LOW_CONFIDENCE_ROW`, `PAGE_NEEDS_REVIEW`,
`GSTIN_FORMAT_INVALID`, `FIELD_NOT_FOUND`, `TOTAL_NOT_FOUND`, `NO_LINE_ITEMS`, `SKEW_CORRECTED`, `ORIENTATION_CORRECTED`.

## Search and chat
| | |
|---|---|
| `POST /search` `{client_id, query, document_id?}` | `{query, results:[Evidence], cache: HIT\|MISS, retrieval_ms, index_version}`; Evidence = `{label, document_id, document_name, page, bbox, quote, context, section_path, chunk_id, score, sources:[vector,bm25]}` |
| `POST /chat/ask` `{client_id, question, session_id?, document_id?}` | `{session_id, message_id, answer, found, llm_status: ok\|unavailable\|skipped\|invalid_output, llm_message?, citations:[Citation], conflicts:[str], limitations?, cache, retrieval_ms, index_version}` |
| `POST/GET /chat/sessions` · `GET /chat/sessions/{id}/messages` | history with persisted citations |

## Operations
`GET /health` → `{status, checks:{database,pgvector,redis}, llm_configured}`; `GET /health/worker` → Celery ping.
`POST /jobs/debug/fault` exists only when `ENABLE_FAULT_INJECTION=true` (404 otherwise).

## Limits
25 MB/file, 20 files/batch, 60 pages/document, 50 PDFs + 50 images per workspace; PDF/PNG/JPEG only (by magic bytes).
