"""Hybrid retrieval: pgvector cosine + BM25, fused with Reciprocal Rank Fusion.

Scope is enforced in SQL: chunk.client_id = :client AND document READY (extraction and indexing),
optionally a single document. Retrieval returns CLAUSE-level hits, then attaches the parent section
as context, never whole documents."""
import re
import time
import uuid
from dataclasses import asdict, dataclass, field

from rank_bm25 import BM25Plus
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models import ClientWorkspace, Document, DocumentChunk, DocumentEmbedding, READY
from app.services.embeddings.embedder import embed_texts, model_id
from app.services.retrieval import cache

RETRIEVABLE = ("clause", "table", "summary", "text")
STOP = set("a an the of and or to in on for is are was were be by with what which who whom whose when where how does do did "
           "this that these those it its as at from any our their there if not no than then so such can may shall will "
           "state states stated say says tell me us please".split())
CUE_RE = re.compile(r"\b(overrid\w*|supersed\w*|notwithstanding|amend(?:s|ed|ment|ments)?|"
                    r"except (?:as|that|for|where|when)|standard shipments only|applies to standard|"
                    r"does not (?:change|state)|specific rule|instead of|prevails?)\b", re.I)


def tokens(text: str) -> list[str]:
    out: list[str] = []
    for t in re.findall(r"[a-z0-9]+(?:[-_/.][a-z0-9]+)*", text.lower()):
        out.append(t)
        if re.search(r"[-_/.]", t):
            out.extend(p for p in re.split(r"[-_/.]", t) if p)
    return out


def content_tokens(text: str) -> set[str]:
    return {t for t in tokens(text) if t not in STOP and len(t) > 1}


@dataclass
class Evidence:
    chunk_id: str
    document_id: str
    document_name: str
    page: int
    bbox: list[float] | None
    quote: str
    context: str | None
    section_path: str | None
    kind: str
    score: float
    vec_sim: float | None
    sources: list[str] = field(default_factory=list)
    needs_review: bool = False


@dataclass
class RetrievalResult:
    evidence: list[Evidence]
    gate_passed: bool          # False => nothing in the workspace plausibly answers the query
    best_similarity: float
    lexical_overlap: float


def _strip_path_line(text: str, section_path: str | None) -> str:
    first, _, rest = text.partition("\n")
    return rest if rest and section_path and first.strip() == section_path.strip() else text


def _base_stmt(client_id: uuid.UUID, document_id: uuid.UUID | None):
    cond = [DocumentChunk.client_id == client_id, Document.indexing_status == READY,
            Document.extraction_status == READY, DocumentChunk.kind.in_(RETRIEVABLE)]
    if document_id:
        cond.append(DocumentChunk.document_id == document_id)
    return cond


REF_RE = re.compile(r"\b(?:section|clause|schedule)\s+0*(\d{1,2})(?:\.\d{1,2})?\b", re.I)


def _follow_references(db: Session, top_chunks: list[DocumentChunk], qvec: list[float], already: set,
                       limit: int = 2) -> list[DocumentChunk]:
    """If a retrieved clause points at another section ("overrides the standard deadline in Section 01"),
    pull in that section's clause that best matches the question, so a general-vs-specific conflict is
    visible even when the general clause alone would not rank. Same document, same tenant scope."""
    found: list[DocumentChunk] = []
    dist = DocumentEmbedding.embedding.cosine_distance(qvec)
    for c in top_chunks:
        own = re.match(r".*?>\s*0*(\d{1,2})\.", c.section_path or "")
        own_n = int(own.group(1)) if own else None
        for n in {int(m) for m in REF_RE.findall(c.text)}:
            if n == own_n:
                continue
            rows = db.scalars(
                select(DocumentChunk).join(DocumentEmbedding, DocumentEmbedding.chunk_id == DocumentChunk.id)
                .where(DocumentChunk.document_id == c.document_id, DocumentChunk.client_id == c.client_id,
                       DocumentChunk.kind == "clause", DocumentChunk.section_path.op("~")(rf"> 0*{n}\. "))
                .order_by(dist).limit(1)).all()
            for r in rows:
                if r.id not in already and all(r.id != f.id for f in found):
                    found.append(r)
    return found[:limit]


def retrieve_fresh(db: Session, client_id: uuid.UUID, query: str, document_id: uuid.UUID | None = None) -> RetrievalResult:
    s = get_settings()
    cond = _base_stmt(client_id, document_id)
    qvec = embed_texts([query])[0]

    dist = DocumentEmbedding.embedding.cosine_distance(qvec)
    vec_rows = db.execute(
        select(DocumentChunk.id, dist.label("d"))
        .join(DocumentEmbedding, DocumentEmbedding.chunk_id == DocumentChunk.id)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(*cond, DocumentEmbedding.model_id == model_id())
        .order_by(dist).limit(s.retrieval_candidates)).all()
    vec_rank = {r.id: i for i, r in enumerate(vec_rows)}
    vec_sim = {r.id: 1.0 - float(r.d) for r in vec_rows}

    corpus = db.execute(
        select(DocumentChunk.id, DocumentChunk.text).join(Document, Document.id == DocumentChunk.document_id)
        .where(*cond)).all()
    bm_rank: dict[uuid.UUID, int] = {}
    bm_score: dict[uuid.UUID, float] = {}
    if corpus:
        bm = BM25Plus([tokens(t) for _, t in corpus])
        qt = [t for t in tokens(query) if t not in STOP]
        scores = bm.get_scores(qt) if qt else [0.0] * len(corpus)
        order = sorted(range(len(corpus)), key=lambda i: scores[i], reverse=True)[: s.retrieval_candidates]
        floor = min(scores) if len(scores) else 0.0
        for rank, i in enumerate(order):
            if scores[i] > floor + 1e-9:  # BM25Plus gives every doc a baseline; ignore non-matches
                bm_rank[corpus[i][0]] = rank
                bm_score[corpus[i][0]] = float(scores[i])

    fused: dict[uuid.UUID, float] = {}
    for rk in (vec_rank, bm_rank):
        for cid, r in rk.items():
            fused[cid] = fused.get(cid, 0.0) + 1.0 / (60 + r)
    ranked = sorted(fused, key=lambda c: fused[c], reverse=True)
    if not ranked:
        return RetrievalResult([], False, 0.0, 0.0)

    top = ranked[: s.retrieval_top_k]
    chunks = {c.id: c for c in db.scalars(select(DocumentChunk).where(DocumentChunk.id.in_(ranked[:20])))}
    # conflict/override awareness: pull in nearby-ranked chunks that carry override/exception wording
    extras = [c for c in ranked[s.retrieval_top_k:20] if c in chunks and CUE_RE.search(chunks[c].text)][:3]
    refs = _follow_references(db, [chunks[c] for c in top[:3]], qvec, set(top) | set(extras))
    for r in refs:
        chunks[r.id] = r
        fused.setdefault(r.id, 0.0)
    selected = top + extras + [r.id for r in refs]
    ref_ids = {r.id for r in refs}

    docs ={d.id: d for d in db.scalars(select(Document).where(Document.id.in_({chunks[c].document_id for c in selected})))}
    parents = {}
    pids = {chunks[c].parent_chunk_id for c in selected if chunks[c].parent_chunk_id}
    if pids:
        parents = {p.id: p for p in db.scalars(select(DocumentChunk).where(DocumentChunk.id.in_(pids)))}

    evidence: list[Evidence] = []
    for cid in selected:
        c = chunks[cid]
        src = (["vector"] if cid in vec_rank else []) + (["bm25"] if cid in bm_rank else []) + \
              (["reference"] if cid in ref_ids else [])
        parent = parents.get(c.parent_chunk_id)
        context = parent.text[:2400] if parent else None
        evidence.append(Evidence(
            chunk_id=str(cid), document_id=str(c.document_id), document_name=docs[c.document_id].original_filename,
            page=c.page_no, bbox=c.bbox, quote=_strip_path_line(c.text, c.section_path)[:1800], context=context,
            section_path=c.section_path, kind=c.kind, score=round(fused[cid], 5), vec_sim=vec_sim.get(cid),
            sources=src, needs_review=c.needs_review))

    best_sim = max(vec_sim.values()) if vec_sim else 0.0
    q_tokens = content_tokens(query)
    top_text = " ".join(chunks[c].text for c in top[:3])
    overlap = len(q_tokens & content_tokens(top_text)) / len(q_tokens) if q_tokens else 0.0
    gate = best_sim >= s.min_vector_similarity or overlap >= 0.6
    return RetrievalResult(evidence, gate, round(best_sim, 4), round(overlap, 3))


def retrieve(db: Session, client: ClientWorkspace, query: str, document_id: uuid.UUID | None = None):
    """Cached retrieval. Returns (RetrievalResult, 'HIT'|'MISS', elapsed_ms, index_version).
    index_version is re-read from Postgres on every call, so a document that became searchable
    since the entry was written changes the key and the old entry is bypassed."""
    t0 = time.perf_counter()
    db.refresh(client)
    version = client.index_version
    key = cache.make_key(client.firm_id, client.id, version, query, document_id)
    hit = cache.get(key)
    if hit is not None:
        res = RetrievalResult([Evidence(**e) for e in hit["evidence"]], hit["gate_passed"], hit["best_similarity"],
                              hit["lexical_overlap"])
        return res, "HIT", (time.perf_counter() - t0) * 1000, version
    res = retrieve_fresh(db, client.id, query, document_id)
    cache.put(key, {"evidence": [asdict(e) for e in res.evidence], "gate_passed": res.gate_passed,
                    "best_similarity": res.best_similarity, "lexical_overlap": res.lexical_overlap})
    return res, "MISS", (time.perf_counter() - t0) * 1000, version
