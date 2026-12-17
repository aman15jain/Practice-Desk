"""Tenant-scoped document queries. Every function takes the client_id that AccessService has
ALREADY authorised; there is deliberately no unscoped get-by-id for tenant tables."""
import uuid

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import NotFound
from app.models import ClientWorkspace, Document, FAILED, PROCESSING, QUEUED, READY


def get_document(db: Session, client_id: uuid.UUID, document_id: uuid.UUID) -> Document:
    doc = db.scalar(select(Document).where(Document.id == document_id, Document.client_id == client_id))
    if doc is None:
        raise NotFound("Document not found")
    return doc


def list_documents(db: Session, client_id: uuid.UUID, *, status: str | None = None, q: str | None = None,
                   limit: int = 50, offset: int = 0) -> tuple[list[Document], int]:
    stmt = select(Document).where(Document.client_id == client_id)
    if q:
        stmt = stmt.where(Document.original_filename.ilike(f"%{q}%"))
    docs = list(db.scalars(stmt.order_by(Document.created_at.desc())))
    if status:
        docs = [d for d in docs if d.status == status.upper()]
    return docs[offset: offset + limit], len(docs)


def count_by_status(db: Session, client_ids: list[uuid.UUID]) -> dict[uuid.UUID, dict[str, int]]:
    out = {cid: {"total": 0, READY: 0, PROCESSING: 0, FAILED: 0} for cid in client_ids}
    if not client_ids:
        return out
    rows = db.execute(
        select(Document.client_id, Document.extraction_status, Document.indexing_status, func.count())
        .where(Document.client_id.in_(client_ids))
        .group_by(Document.client_id, Document.extraction_status, Document.indexing_status)
    ).all()
    for cid, ext, idx, n in rows:
        d = Document(extraction_status=ext, indexing_status=idx)
        s = d.status
        out[cid]["total"] += n
        out[cid][PROCESSING if s in (QUEUED, PROCESSING) else s] += n
    return out


def bump_index_version(db: Session, client_id: uuid.UUID) -> int:
    """Atomic increment; callers do this in the same transaction that changes searchable content."""
    return db.execute(
        ClientWorkspace.__table__.update().where(ClientWorkspace.id == client_id)
        .values(index_version=ClientWorkspace.index_version + 1).returning(ClientWorkspace.index_version)
    ).scalar_one()
