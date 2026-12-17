# Cache Design

## What is cached
The **retrieval result** (ranked, context-expanded evidence set + gate decision) for `(firm, client, query, document filter)`.
Not cached: authorization, LLM answers, extraction views. The LLM is called on every non-abstained question, so answers always
reflect the current prompt/model; the expensive, repeatable part (embedding + vector search + BM25 + fusion over the workspace) is reused.

## Key
```
pd:rc:v1:{firm_id}:{client_id}:{index_version}:{sha1(embedding_model)[:8]}:{sha1(retrieval_cfg)[:8]}:{document_id|all}:{sha1(normalised_query)}
```
| Component | Purpose |
|---|---|
| firm_id, client_id | tenant scoping — a key can never match another tenant |
| index_version | per-workspace counter bumped in the same transaction that makes a document READY (and on re-index) → new/changed content changes the key, old entries are unreachable |
| embedding model hash, retrieval config hash (top-k, candidates, threshold, fusion version) | model or tuning changes can't serve old rankings |
| document filter | "all documents" vs one document are different entries |
| normalised query (lower-case, collapsed whitespace) | trivially different phrasings share an entry |

## Size, lifetime, invalidation
- TTL `CACHE_TTL_SECONDS` = 900 s; value is JSON of ≤ ~10 evidence items (a few KB); Redis `maxmemory 256mb`, `volatile-lru`
  (only TTL'd cache keys are evicted, never queue data it shares with the broker in the demo setup).
- **Invalidation is by construction**: `index_version` is re-read from Postgres on every request (`db.refresh(client)`), so after a
  document becomes searchable the next query computes a new key and cannot hit stale data. No scan/delete race, nothing to forget.
- Never stale across tenants or filters by key design.
- Fail-open: any Redis error → recompute (the cache is an optimisation only).

## Observability
Each response carries `cache: HIT|MISS`, `retrieval_ms`, `index_version`; the UI shows them on every answer/search. Redis counters
`pd:cache:hits`/`pd:cache:misses`. Measured locally: MISS ≈ 20–30 ms, HIT ≈ 1 ms (evaluation E07).

## Tests
`test_retrieval_cache_chat.py`: HIT on repeat, MISS after a new document becomes READY, MISS for a different filter/client/model/config,
no cross-tenant sharing, fail-open when Redis is unavailable; evaluation E07 on the live stack.
