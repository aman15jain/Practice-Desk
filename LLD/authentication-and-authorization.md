# Authentication and Authorization

## Authentication flow
1. `register` (new firm **or** valid invitation) / `login` → Argon2 verify → JWT `{sub=user_id, iat, exp(8h), jti}` HS256.
2. `current_user` dependency decodes the token, loads the user, 401 if invalid/expired/unknown.
3. The frontend stores the token in `localStorage`, attaches it via an Axios interceptor, and on any 401 (except login/register)
   clears all cached data and returns to `/login`.

## Authorization model
Roles: firm-level `owner | admin | accountant`; workspace-level `accountant | client_user`.
`AccessService(db, user)` is the only code that decides access:

```
client_access(client_id, manage=False):
  client = get(client_id)
  if client is None                                   -> 404
  fm = user's FirmMembership in client.firm            # may be None
  cm = user's ClientMembership for client              # may be None
  if fm is None and cm is None                         -> 404   (other firm: do not reveal existence)
  if fm.role in (owner, admin)                         -> manager (full)
  if cm is not None                                    -> role = cm.role (accountant | client_user)
  else (firm accountant, not assigned)                 -> 403
  if manage and not manager                            -> 403
```
`accessible_clients()` powers `/auth/me`, `/clients` and the dashboard with the same rules. Every router that touches a
document, job, chat session, export or citation resolves the **owning client first** and calls `client_access`; there is no
route that takes a bare tenant-owned id without it (`load_document`, jobs, chat sessions all follow this).

## Role matrix
| Action | owner | admin | accountant (assigned) | accountant (unassigned) | client_user |
|---|---|---|---|---|---|
| see/open client, documents, extraction | ✔ | ✔ | ✔ | 403 | ✔ (own workspace) |
| upload, retry, search, ask | ✔ | ✔ | ✔ | 403 | ✔ |
| create client / edit client | ✔ | ✔ | ✗ | ✗ | ✗ |
| assign members to a client | ✔ | ✔ | ✗ | ✗ | ✗ |
| invite members / change roles | ✔ | admin→accountant/client_user only | ✗ | ✗ | ✗ |
| invite admins | ✔ | ✗ | ✗ | ✗ | ✗ |
Another firm's users and a client user outside their workspace always get 404.

## Invitations
`token = secrets.token_urlsafe(32)`; only `sha256(token)` stored. Valid when not accepted, not expired (7 days) and the
registering/accepting user's email equals the invited email (else 403 `invitation_email_mismatch`). Accepting marks it used.
Firm roles create a `FirmMembership`; `client_user` invitations (which carry a `client_id`) create only a `ClientMembership`.
An accountant is assigned to a workspace afterwards via `POST /clients/{id}/members` (the user must already be a firm member).

## Tests
`tests/test_auth_tenancy.py`, `tests/test_scenario_isolation.py`; harness check E10.
