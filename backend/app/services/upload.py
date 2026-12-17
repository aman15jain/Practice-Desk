import hashlib
import logging
import re
import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.logging import log
from app.models import ClientWorkspace, Document, ProcessingJob, QUEUED, User
from app.schemas.api import UploadItemResult
from app.storage.backends import get_storage
from app.workers import dispatch

logger = logging.getLogger(__name__)

MAGIC = {
    b"%PDF-": "application/pdf",
    b"\x89PNG\r\n\x1a\n": "image/png",
    b"\xff\xd8\xff": "image/jpeg",
}


@dataclass
class IncomingFile:
    filename: str
    data: bytes


def detect_type(data: bytes) -> str | None:
    """Trust the bytes, not the client-declared Content-Type or extension."""
    for magic, ctype in MAGIC.items():
        if data.startswith(magic):
            return ctype
    return None


def safe_filename(name: str) -> str:
    name = name.replace("\\", "/").split("/")[-1]
    name = re.sub(r"[\x00-\x1f\x7f]", "", name).strip().strip(".")
    return (name or "unnamed")[:200]


def _reject(filename: str, code: str, message: str) -> UploadItemResult:
    return UploadItemResult(filename=filename, result="rejected", code=code, message=message)


def process_upload(db: Session, *, client: ClientWorkspace, user: User, files: list[IncomingFile]) -> list[UploadItemResult]:
    s = get_settings()
    storage = get_storage()
    results: list[UploadItemResult] = []

    pdfs = db.scalar(select(func.count()).select_from(Document).where(
        Document.client_id == client.id, Document.content_type == "application/pdf")) or 0
    imgs = db.scalar(select(func.count()).select_from(Document).where(
        Document.client_id == client.id, Document.content_type != "application/pdf")) or 0

    if len(files) > s.max_files_per_batch:
        return [_reject(f.filename, "batch_too_large",
                        f"At most {s.max_files_per_batch} files per batch; split your upload.") for f in files]

    for f in files:
        name = safe_filename(f.filename)
        data = f.data
        if not data:
            results.append(_reject(name, "empty_file", "The file is empty."))
            continue
        if len(data) > s.max_upload_mb * 1024 * 1024:
            results.append(_reject(name, "too_large", f"File exceeds the {s.max_upload_mb} MB limit."))
            continue
        ctype = detect_type(data)
        if ctype is None:
            results.append(_reject(name, "unsupported_type", "Unsupported file type. Upload a PDF, PNG or JPEG."))
            continue

        sha = hashlib.sha256(data).hexdigest()
        existing = db.scalar(select(Document).where(Document.client_id == client.id, Document.sha256 == sha))
        if existing:
            results.append(_duplicate(name, existing))
            continue

        if ctype == "application/pdf" and pdfs >= s.max_pdfs_per_client:
            results.append(_reject(name, "pdf_limit", f"This workspace already holds {s.max_pdfs_per_client} PDFs (the limit)."))
            continue
        if ctype != "application/pdf" and imgs >= s.max_images_per_client:
            results.append(_reject(name, "image_limit", f"This workspace already holds {s.max_images_per_client} images (the limit)."))
            continue

        key = f"{client.firm_id}/{client.id}/{sha}"
        storage.put(key, data)  # content-addressed + atomic; safe to repeat
        doc = Document(firm_id=client.firm_id, client_id=client.id, original_filename=name, content_type=ctype,
                       size_bytes=len(data), sha256=sha, storage_key=key, uploaded_by=user.id,
                       extraction_status=QUEUED, indexing_status=QUEUED)
        try:
            with db.begin_nested():  # savepoint: a race on the unique key must not poison the batch
                db.add(doc)
                db.flush()
                job = ProcessingJob(document_id=doc.id, firm_id=doc.firm_id, client_id=doc.client_id,
                                    stage="extraction", status=QUEUED, max_attempts=s.max_job_attempts)
                db.add(job)
                db.flush()
        except IntegrityError:
            existing = db.scalar(select(Document).where(Document.client_id == client.id, Document.sha256 == sha))
            if existing:
                results.append(_duplicate(name, existing))
                continue
            raise
        db.commit()
        if ctype == "application/pdf":
            pdfs += 1
        else:
            imgs += 1
        dispatch.enqueue_extraction(doc.id, is_image=ctype != "application/pdf")
        log(logger, "document_accepted", document_id=str(doc.id), client_id=str(client.id), bytes=len(data))
        results.append(UploadItemResult(filename=name, result="accepted", document_id=doc.id, job_id=job.id,
                                        status=doc.status))
    return results


def _duplicate(name: str, existing: Document) -> UploadItemResult:
    note = ""
    if existing.status == "FAILED":
        note = " It previously failed; use Retry on the existing document."
    return UploadItemResult(
        filename=name, result="duplicate", document_id=existing.id, duplicate_of=existing.id, status=existing.status,
        code="duplicate_content",
        message=f"Identical content already exists in this workspace as '{existing.original_filename}'. "
                f"No new record was created.{note}")
