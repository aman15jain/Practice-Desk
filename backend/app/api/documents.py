import re
import uuid

from fastapi import APIRouter, Depends, File, Query, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.deps import access_service, current_user
from app.core.config import get_settings
from app.core.errors import AppError, Conflict, NotFound
from app.db.session import get_db
from app.models import Document, FAILED, ProcessingJob, QUEUED, User
from app.repositories.documents import get_document, list_documents
from app.schemas.api import DocumentOut, ExtractionOut, JobOut, UploadOut
from app.services.access import AccessService
from app.services.extraction.view import build_extraction_view
from app.services.upload import IncomingFile, process_upload
from app.storage.backends import get_storage
from app.workers import dispatch

router = APIRouter(prefix="/api", tags=["documents"])


def load_document(db: Session, acc: AccessService, document_id: uuid.UUID) -> Document:
    """Resolve a document id to a row ONLY if the caller may access its client workspace."""
    doc = db.get(Document, document_id)
    if doc is None:
        raise NotFound("Document not found")
    acc.client_access(doc.client_id)  # 404 other firm / 403 unassigned
    return get_document(db, doc.client_id, document_id)


def _out(d: Document) -> DocumentOut:
    return DocumentOut(id=d.id, client_id=d.client_id, original_filename=d.original_filename,
                       content_type=d.content_type, size_bytes=d.size_bytes, sha256=d.sha256,
                       page_count=d.page_count, doc_type=d.doc_type, status=d.status,
                       extraction_status=d.extraction_status, indexing_status=d.indexing_status,
                       error_stage=d.error_stage, error_code=d.error_code, error_message=d.error_message,
                       created_at=d.created_at, ready_at=d.ready_at)


@router.post("/clients/{client_id}/documents/upload", response_model=UploadOut, status_code=status.HTTP_202_ACCEPTED)
async def upload_documents(client_id: uuid.UUID, response: Response, files: list[UploadFile] = File(...),
                           user: User = Depends(current_user), acc: AccessService = Depends(access_service),
                           db: Session = Depends(get_db)):
    a = acc.client_access(client_id)
    s = get_settings()
    cap = s.max_upload_mb * 1024 * 1024 + 1
    incoming = []
    for f in files:
        data = await f.read(cap)  # never buffer more than limit+1 bytes per file
        incoming.append(IncomingFile(filename=f.filename or "unnamed", data=data))
    results = process_upload(db, client=a.client, user=user, files=incoming)
    if results and all(r.result == "rejected" for r in results):
        response.status_code = 422
    return UploadOut(results=results)


@router.get("/clients/{client_id}/documents")
def documents_list(client_id: uuid.UUID, status_filter: str | None = Query(default=None, alias="status"),
                   q: str | None = None, limit: int = Query(50, ge=1, le=200), offset: int = Query(0, ge=0),
                   acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    acc.client_access(client_id)
    items, total = list_documents(db, client_id, status=status_filter, q=q, limit=limit, offset=offset)
    return {"items": [_out(d) for d in items], "total": total, "limit": limit, "offset": offset}


@router.get("/documents/{document_id}", response_model=DocumentOut)
def document_detail(document_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    return _out(load_document(db, acc, document_id))


@router.get("/documents/{document_id}/file")
def document_file(document_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    doc = load_document(db, acc, document_id)
    try:
        data = get_storage().get(doc.storage_key)
    except FileNotFoundError:
        raise NotFound("Original file is missing from storage")
    name = re.sub(r'[^A-Za-z0-9._ -]', "_", doc.original_filename)
    return Response(content=data, media_type=doc.content_type,
                    headers={"Content-Disposition": f'inline; filename="{name}"', "X-Content-Type-Options": "nosniff",
                             "Cache-Control": "private, no-store"})


@router.get("/documents/{document_id}/extraction", response_model=ExtractionOut)
def document_extraction(document_id: uuid.UUID, acc: AccessService = Depends(access_service),
                        db: Session = Depends(get_db)):
    """Documented extraction contract: transcription, fields, line items, totals, warnings, provenance."""
    return build_extraction_view(db, load_document(db, acc, document_id))


@router.post("/documents/{document_id}/retry", response_model=DocumentOut, status_code=status.HTTP_202_ACCEPTED)
def document_retry(document_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    """Safe + idempotent: only FAILED documents are re-queued; derived rows are replaced, not appended."""
    doc = load_document(db, acc, document_id)
    if doc.status != FAILED:
        raise Conflict(f"Only failed documents can be retried (status is {doc.status}).", code="not_failed")
    stage = doc.error_stage or ("extraction" if doc.extraction_status == FAILED else "indexing")
    s = get_settings()
    if stage == "extraction":
        doc.extraction_status = QUEUED
        doc.indexing_status = QUEUED
    else:
        doc.indexing_status = QUEUED
    doc.error_stage = doc.error_code = doc.error_message = None
    db.add(ProcessingJob(document_id=doc.id, firm_id=doc.firm_id, client_id=doc.client_id, stage=stage,
                         status=QUEUED, max_attempts=s.max_job_attempts))
    db.commit()
    if stage == "extraction":
        dispatch.enqueue_extraction(doc.id, is_image=doc.content_type != "application/pdf")
    else:
        dispatch.enqueue_indexing(doc.id)
    return _out(doc)
