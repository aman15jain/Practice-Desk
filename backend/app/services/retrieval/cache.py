"""Scoped retrieval cache (Redis).

Cached artifact: the ranked, context-expanded evidence set for (firm, client, query, filter).
Key = pd:rc:v1:{firm}:{client}:{index_version}:{embedding_model}:{cfg_hash}:{filter}:{sha1(query)}

* firm + client in the key  -> never shared across tenants
* index_version             -> bumped in the same txn that makes a document searchable; stale keys
                               simply stop matching (bypass by construction, no scan/delete races)
* embedding model + cfg     -> a model or retrieval-config change misses
* filter                    -> 'all' or a document id
* TTL + Redis volatile-lru  -> bounded lifetime and size
Authorization is checked BEFORE lookup and is never cached."""
import hashlib
import json
import re
import uuid
from functools import lru_cache

import redis

from app.core.config import get_settings


@lru_cache
def _client() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=2, socket_connect_timeout=2)


def normalize_query(q: str) -> str:
    return re.sub(r"\s+", " ", q.strip().lower())


def retrieval_cfg_hash() -> str:
    s = get_settings()
    raw = f"{s.retrieval_top_k}|{s.retrieval_candidates}|{s.min_vector_similarity}|rrf60|bm25plus|v1"
    return hashlib.sha1(raw.encode()).hexdigest()[:8]


def make_key(firm_id: uuid.UUID, client_id: uuid.UUID, index_version: int, query: str, document_id: uuid.UUID | None) -> str:
    s = get_settings()
    model = hashlib.sha1(s.embedding_model.encode()).hexdigest()[:8]
    qh = hashlib.sha1(normalize_query(query).encode()).hexdigest()
    return f"pd:rc:v1:{firm_id}:{client_id}:{index_version}:{model}:{retrieval_cfg_hash()}:{document_id or 'all'}:{qh}"


def get(key: str) -> dict | None:
    try:
        raw = _client().get(key)
        if raw is not None:
            _client().incr("pd:cache:hits")
            return json.loads(raw)
        _client().incr("pd:cache:misses")
    except redis.RedisError:
        return None  # cache is an optimisation only: fail open to a fresh computation
    return None


def put(key: str, value: dict) -> None:
    try:
        _client().set(key, json.dumps(value), ex=get_settings().cache_ttl_seconds)
    except redis.RedisError:
        pass


def stats() -> dict:
    try:
        c = _client()
        return {"hits": int(c.get("pd:cache:hits") or 0), "misses": int(c.get("pd:cache:misses") or 0)}
    except redis.RedisError:
        return {"hits": 0, "misses": 0}
