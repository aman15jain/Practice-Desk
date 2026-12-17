import uuid
from datetime import datetime, timezone

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import (Document, DocumentChunk, DocumentEmbedding, DocumentPage, ExtractedField, READY)
from app.repositories.documents import bump_index_version
from app.services.embeddings.embedder import embed_texts, model_id
from app.services.retrieval.chunker import chunk_document


def index_document_content(db: Session, doc: Document) -> int:
    """Chunk -> embed -> write chunks+vectors -> flip READY -> bump index_version.
    Embeddings are computed BEFORE touching the index, and the replace+flip happens in the caller's
    single transaction, so searchers never see a half-written document: either the old state (not
    READY) or the complete new one."""
    db.flush()  # sessions run with autoflush off: make pending extraction rows visible to the queries below
    pages = list(db.scalars(select(DocumentPage).where(DocumentPage.document_id == doc.id).order_by(DocumentPage.page_no)))
    fields = list(db.scalars(select(ExtractedField).where(ExtractedField.document_id == doc.id)))
    specs = chunk_document(doc.original_filename, doc.doc_type, pages, fields)
    embed_specs = [s for s in specs if s.embed]
    vectors = embed_texts([s.text for s in embed_specs])  # slow part, outside the write phase

    db.execute(delete(DocumentChunk).where(DocumentChunk.document_id == doc.id))  # idempotent replace
    ids: dict[int, uuid.UUID] = {id(s): uuid.uuid4() for s in specs}
    key_to_id = {s.key: ids[id(s)] for s in specs if s.key}
    for idx, s in enumerate(specs):
        db.add(DocumentChunk(
            id=ids[id(s)], document_id=doc.id, firm_id=doc.firm_id, client_id=doc.client_id, chunk_index=idx,
            kind=s.kind, page_no=s.page_no, end_page_no=s.end_page_no, section_path=s.section_path,
            parent_chunk_id=key_to_id.get(s.parent_key) if s.parent_key else None, text=s.text, bbox=s.bbox,
            needs_review=s.needs_review, token_count=len(s.text.split())))
    db.flush()
    mid = model_id()
    for s, v in zip(embed_specs, vectors):
        db.add(DocumentEmbedding(chunk_id=ids[id(s)], model_id=mid, dim=len(v), embedding=v))
    db.flush()
    doc.indexing_status = READY
    doc.ready_at = datetime.now(timezone.utc)
    bump_index_version(db, doc.client_id)  # invalidates every cached retrieval for this workspace
    return len(specs)
