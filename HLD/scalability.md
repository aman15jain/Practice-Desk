# Scalability

Describes how the system is built to behave as load grows, what is measured today, and what is only reasoned. Numbers
marked *measured* come from the local Docker stack on a developer laptop (CPU only); everything else is an assumption.

## Assumptions (sizing basis)
| Assumption | Value | Why it matters |
|---|---|---|
| Firms | 10²–10³; 5–50 client workspaces each | tenant-keyed indexes and cache keys, no global scans |
| Documents per workspace | ≤ 100 (hard caps: 50 PDFs + 50 images, 60 pages/doc, 25 MB/file, 20 files/batch) | bounds per-workspace retrieval to ~10³–10⁴ chunks |
| Uploads | bursty: month-end batches of 10–20 files per client | queue absorbs bursts; user sees QUEUED immediately |
| Queries | interactive, a few per minute per active user; heavily repeated within a session | cache + per-workspace candidate sets |
| Scanned share | 20–40 % of pages | OCR (CPU, seconds per page) dominates processing cost |

## Where the time goes (measured, local CPU)
- Native-text invoice: well under a second of extraction. Scanned 2-page invoice: several seconds (300 dpi render, OpenCV
  preprocessing, Tesseract). A 24-page native agreement indexes in a few seconds, dominated by embedding.
- Retrieval (cache MISS): ~20–30 ms for a workspace of this size (pgvector HNSW + in-process BM25 over the workspace's
  chunks); cache HIT ≈ 1 ms (evaluation E07).

## Horizontal scaling model
- **API**: stateless (JWT, no server sessions) → scale replicas behind a load balancer.
- **Workers**: stateless Celery consumers. State lives in Postgres (job rows), Redis carries only ids. Three queues
  (`extract_native`, `extract_ocr`, `index`) so slow OCR cannot starve fast native/index work; scale each pool independently
  (`-Q` per worker group).
- **Postgres**: the single stateful tier. Every hot query is filtered by `client_id`/`firm_id`, which are leading columns of
  the relevant indexes. Vector search uses an HNSW cosine index plus a `client_id` filter. Read replicas are the first lever;
  partitioning by firm is the second (not implemented).
- **Redis**: cache + broker. Cache keys are scoped and TTL'd; `maxmemory-policy volatile-lru` evicts cache keys only.
  Production should use separate Redis instances for broker and cache so cache pressure cannot affect job delivery.

## Signals to scale on
**Backlog signals (workers):**
- queue depth per queue (`LLEN extract_ocr` etc.) and age of the oldest QUEUED job (`now - created_at`);
- count of PROCESSING jobs with expired leases (`/api/health/worker`, sweeper log line `recovered=…`);
- FAILED rate and `error_class` distribution (a spike of `worker_lost` ⇒ memory/OOM, of `transient` ⇒ a dependency).
Rule of thumb: add OCR workers when the oldest QUEUED OCR job is older than ~2 minutes for 5 minutes; add native/index
workers when queue depth stays above 2× concurrency.

**Query signals (API/DB):** p95 of `retrieval_ms` on MISS (returned on every response), cache hit ratio
(`pd:cache:hits` / `pd:cache:misses` counters in Redis), p95 end-to-end `/api/chat/ask` latency split into retrieval vs LLM,
DB connection saturation (pool is 10 + 10 overflow per API process). Scale API replicas on CPU/latency; add a read replica
when MISS latency rises with corpus size.

## OCR fairness (noisy-neighbour control)
OCR is the expensive, long-running resource, so it is metered *per firm*: a Redis semaphore with `OCR_SLOTS_PER_FIRM`
(default 2) slots, each with a TTL so a crashed worker cannot leak a slot. A job that cannot obtain a slot is **deferred
(re-queued with a short countdown), not dropped and not counted as a failed attempt**, up to `OCR_MAX_DEFER`. Result: one firm
uploading 20 scans occupies at most 2 OCR workers at a time; other firms' scans and every firm's native/index work continue.
Verified by `test_firm_ocr_slots_bound_concurrency_and_isolate_firms` and `test_firm_a_queries_ready_documents_while_firm_b_upload_is_processing`.
Not implemented: weighted/priority scheduling between firms, per-plan quotas.

## Slow or failing dependencies
| Dependency | Behaviour |
|---|---|
| Gemini slow/down/quota | request timeout (`LLM_TIMEOUT_SECONDS`=45) → response with `llm_status="unavailable"` **plus the retrieved evidence**; nothing is fabricated; retrieval and cache are unaffected |
| Gemini returns invalid/uncited output | withheld (`invalid_output`); evidence still shown |
| Redis down | cache fails open (every query computes fresh); uploads still persist in Postgres and are re-dispatched by the sweeper when Redis returns; OCR slot acquisition errors defer the job |
| Broker enqueue fails at upload | upload still returns 202; document stays QUEUED; sweeper re-sends after 3 minutes |
| Worker killed mid-job | lease expires → sweeper re-queues (bounded by `max_attempts`) |
| Object storage slow | upload is synchronous to storage by design (the 202 means "durably stored"); worker reads are retried as transient errors |
| Embedding model | loaded once per worker/API process; a load failure fails indexing as a transient error |

## Cost trade-offs
- **Embeddings locally** (MiniLM, 384-d, CPU) → no per-token embedding spend and no document text leaves the system; cost is
  RAM (torch + model ≈ 1 GB+ per process). This is why a free 512 MB host cannot run the worker.
- **Rule-based extraction** instead of an LLM per page → deterministic, auditable and free at any volume; the cost is
  engineering effort per new document layout.
- **LLM only for the final answer**, over ≤ 6 short evidence passages → a few thousand tokens per uncached question.
  Cache hits on retrieval do not skip the LLM call (answers are not cached; see cache-design.md for why).
- **OCR is CPU-bound**: cost scales with scanned pages; per-firm slots cap peak concurrency and therefore peak spend.
- **Redis memory** capped (256 MB in Compose) with TTL 900 s: an evidence set is a few KB.

## Known scale limits
BM25 is computed in Python over the candidate workspace's chunks per cache miss: fine to ~10⁴ chunks per workspace, but a
larger corpus should move lexical search to Postgres FTS or an external engine. No rate limiting is implemented; a
production deployment should add per-user/per-firm limits at the gateway.
