# Security and Tenancy

## Tenancy model
```
User ──< FirmMembership (owner | admin | accountant) >── Firm ──< ClientWorkspace ──< Document ──< chunks/embeddings/fields
User ──< ClientMembership (accountant | client_user) >── ClientWorkspace
```
Every tenant-owned row carries `firm_id` and `client_id`. Composite foreign keys `(client_id, firm_id)` make it impossible
for a document, chunk, job, chat session or citation to reference a client from a different firm.

## Authorization rules (enforced in one place: `AccessService`)
| Actor | Access |
|---|---|
| Firm owner / admin | manager of **every** client workspace in their firm; manage members and invitations |
| Firm accountant | only workspaces they are explicitly assigned to (via `ClientMembership`) |
| Client user | exactly one workspace; read/upload/ask only; no member or firm management |
| Anyone else | nothing |

Decisions are evaluated on every request, from the database, never cached and never derived from JWT claims (the token
carries only the user id). Response policy avoids existence leaks: a client or document in **another firm** (or a client
user's other workspace) is `404`; a workspace in the caller's **own firm** that they are not assigned to is `403`.
Search, chat, citations, exports, file downloads and job status all go through the same `client_access` check, and every
retrieval SQL statement is additionally filtered by `client_id`.

## Authentication
Argon2id password hashes; HS256 JWT (8 h) with `sub`, `iat`, `exp`, `jti`; bearer header only (no cookies → no CSRF
surface). Invitations: 32-byte URL-safe token, **only its SHA-256 is stored**, single use, expiring, bound to an email, role
and (for client users) a workspace; joining an existing firm is possible only through a valid invitation. Registration can
create a *new* firm but never attach to an arbitrary existing one.
Limitations: logout is stateless (token valid until expiry); no refresh tokens, MFA, password reset or rate limiting.

## Data protection
- Uploads: type detected from magic bytes (PDF/PNG/JPEG), not from the client's filename/Content-Type; size, page, batch and
  per-workspace count limits; filenames sanitised and **never used as a storage path** (key = `{firm}/{client}/{sha256}`,
  validated by regex before use).
- Original files are served only through an authorised endpoint with `Cache-Control: private, no-store` and
  `X-Content-Type-Options: nosniff`; the object store bucket must not be public.
- Secrets only from environment (`.env` is git-ignored; `.env.example` has placeholders). The Gemini key never reaches the
  browser; the frontend only knows the API base URL.
- Documents sent to the LLM are passed as delimited **data**; the LLM has no tools; its output must cite labels that exist in
  the retrieved set or it is withheld. Prompt-injection text inside a document can therefore at worst alter the wording of an
  answer about that same workspace; it cannot reach other tenants' data, tools or the network.
- CORS is an explicit allow-list (`CORS_ORIGINS`), no credentials.
- Structured errors (`{"error": {code, message}}`) never include stack traces or SQL.

## Not implemented (stated plainly)
Postgres row-level security (isolation relies on the application check, composite FKs and query filters; RLS is the next
defence-in-depth step), encryption at rest beyond what the host/DB provides, audit log of reads, rate limiting, malware
scanning of uploads, token revocation, MFA.

## Verification
`test_auth_tenancy.py` (15), `test_scenario_isolation.py` (9) and evaluation E10 exercise: other-firm 404, same-firm
unassigned 403, client-user confinement, cross-tenant citation/file access, switching clients not carrying chat context,
and the invitation rules.
