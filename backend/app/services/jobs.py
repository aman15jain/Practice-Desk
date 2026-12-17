"""Processing stages with persistent state in Postgres (Redis only carries messages).

State machine per stage (extraction | indexing):
    QUEUED -> PROCESSING -> READY
                 |-> QUEUED   (transient error, attempt < max; re-delivered with backoff)
                 |-> FAILED    (permanent error, or attempts exhausted)
FAILED -> QUEUED only via an explicit, authorised retry.

Safety properties
  * claim: SELECT ... FOR UPDATE SKIP LOCKED on the job row -> a duplicate message is a no-op
  * lease: PROCESSING jobs carry lease_expires_at; the sweeper recovers jobs whose worker died
  * idempotent writes: derived rows are replaced inside one transaction
  * bounded retries: attempt counted in the DB, max_attempts from settings (default 3)
  * fairness: OCR work needs a per-firm Redis slot; over-limit work is deferred, not dropped"""
import logging
import random
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import redis
from sqlalchemy import select
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.errors import PermanentError, TransientError
from app.core.logging import log
from app.db.session import db_session
from app.models import Document, FAILED, PROCESSING, ProcessingJob, QUEUED, READY
from app.services.extraction import pipeline
from app.services.extraction.persist import persist_extraction
from app.services.retrieval.indexer import index_document_content
from app.storage.backends import get_storage
from app.workers import dispatch

logger = logging.getLogger(__name__)
TRANSIENT_TYPES = (TransientError, OperationalError, DBAPIError, OSError, redis.RedisError, ConnectionError, TimeoutError)


@dataclass
class Outcome:
    action: str  # done | skipped | retry | deferred | failed | reroute_ocr
    countdown: int = 0
    detail: str = ""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _r() -> redis.Redis:
    return redis.Redis.from_url(get_settings().redis_url, socket_timeout=3, socket_connect_timeout=3)


def backoff(attempt: int) -> int:
    s = get_settings()
    return int(s.retry_backoff_base_seconds * (2 ** max(attempt - 1, 0)) + random.randint(0, 3))


# ------------------------------------------------------------------ fault injection (demo/test)
def _maybe_inject_fault(document_id: uuid.UUID, stage: str) -> None:
    if not get_settings().enable_fault_injection:
        return
    key = f"pd:fault:{document_id}:{stage}"
    r = _r()
    remaining = r.get(key)
    if remaining is not None and int(remaining) > 0:
        r.decr(key)
        raise TransientError(f"Injected transient failure for {stage} (demo)")


# ------------------------------------------------------------------ fairness: per-firm OCR slots
def acquire_ocr_slot(firm_id: uuid.UUID, token: str) -> str | None:
    s = get_settings()
    r = _r()
    for i in range(s.ocr_slots_per_firm):
        key = f"pd:ocr:{firm_id}:{i}"
        if r.set(key, token, nx=True, ex=s.job_lease_seconds):
            return key
    return None


def release_ocr_slot(key: str | None, token: str) -> None:
    if not key:
        return
    try:
        r = _r()
        if r.get(key) == token.encode():
            r.delete(key)
    except redis.RedisError:
        pass  # slot expires on its own via TTL


# ------------------------------------------------------------------ claim / finish helpers
def _claim_job(db: Session, doc: Document, stage: str) -> ProcessingJob | None:
    job = db.scalar(
        select(ProcessingJob).where(ProcessingJob.document_id == doc.id, ProcessingJob.stage == stage,
                                    ProcessingJob.status.in_([QUEUED, PROCESSING]))
        .order_by(ProcessingJob.created_at.desc()).limit(1).with_for_update(skip_locked=True))
    if job is None:
        exists = db.scalar(select(ProcessingJob.id).where(ProcessingJob.document_id == doc.id, ProcessingJob.stage == stage,
                                                          ProcessingJob.status.in_([QUEUED, PROCESSING])))
        if exists:
            return None  # locked by another worker: duplicate delivery
        job = ProcessingJob(document_id=doc.id, firm_id=doc.firm_id, client_id=doc.client_id, stage=stage, status=QUEUED,
                            max_attempts=get_settings().max_job_attempts)
        db.add(job)
        db.flush()
    if job.status == PROCESSING and job.lease_expires_at and job.lease_expires_at > _now():
        return None  # another worker legitimately holds the lease
    return job


def _fail(db: Session, doc: Document, job: ProcessingJob, stage: str, code: str, message: str) -> None:
    job.status = FAILED
    job.error_class, job.error_message, job.finished_at, job.lease_expires_at = code, message[:1000], _now(), None
    if stage == "extraction":
        doc.extraction_status = FAILED
    else:
        doc.indexing_status = FAILED
    doc.error_stage, doc.error_code, doc.error_message = stage, code, message[:1000]


def _handle_exception(db: Session, doc: Document, job: ProcessingJob, stage: str, exc: Exception) -> Outcome:
    db.rollback()
    doc = db.get(Document, doc.id)
    job = db.get(ProcessingJob, job.id)
    if isinstance(exc, PermanentError):
        _fail(db, doc, job, stage, exc.code, str(exc))
        db.commit()
        log(logger, "stage_failed_permanent", document_id=str(doc.id), stage=stage, code=exc.code)
        return Outcome("failed", detail=exc.code)
    code = type(exc).__name__
    if job.attempt >= job.max_attempts:
        _fail(db, doc, job, stage, "retries_exhausted",
              f"{stage.title()} failed after {job.attempt} attempts. Last error: {code}: {str(exc)[:300]}")
        db.commit()
        log(logger, "stage_failed_exhausted", document_id=str(doc.id), stage=stage, attempts=job.attempt)
        return Outcome("failed", detail="retries_exhausted")
    job.status = QUEUED
    job.error_class, job.error_message, job.lease_expires_at = code, str(exc)[:500], None
    if stage == "extraction":
        doc.extraction_status = QUEUED
    else:
        doc.indexing_status = QUEUED
    db.commit()
    delay = backoff(job.attempt)
    log(logger, "stage_retry_scheduled", document_id=str(doc.id), stage=stage, attempt=job.attempt, delay=delay, error=code)
    return Outcome("retry", countdown=delay, detail=code)


# ------------------------------------------------------------------ extraction stage
def run_extraction_stage(document_id: uuid.UUID, on_ocr_queue: bool = False) -> Outcome:
    s = get_settings()
    token = uuid.uuid4().hex
    slot = None
    with db_session() as db:
        doc = db.get(Document, document_id)
        if doc is None:
            return Outcome("skipped", detail="document_missing")
        if doc.extraction_status == READY:  # duplicate delivery after success -> make sure indexing is queued
            if doc.indexing_status in (QUEUED,):
                dispatch.enqueue_indexing(doc.id)
            return Outcome("skipped", detail="already_extracted")
        if doc.extraction_status == FAILED:
            return Outcome("skipped", detail="failed_needs_explicit_retry")
        job = _claim_job(db, doc, "extraction")
        if job is None:
            db.rollback()
            return Outcome("skipped", detail="claimed_elsewhere")
        job.attempt += 1
        job.status, job.started_at = PROCESSING, _now()
        job.lease_expires_at = _now() + timedelta(seconds=s.job_lease_seconds)
        doc.extraction_status = PROCESSING
        db.commit()
        try:
            _maybe_inject_fault(doc.id, "extraction")
            data = get_storage().get(doc.storage_key)
            plan = pipeline.analyze(data, doc.content_type)
            if plan.needs_ocr:
                if not on_ocr_queue:  # heavy path: hand over to the isolated OCR queue (not an attempt)
                    job.attempt -= 1
                    job.status = QUEUED
                    doc.extraction_status = QUEUED
                    db.commit()
                    dispatch.send("app.workers.tasks.extract_document", [str(doc.id), True], "extract_ocr")
                    return Outcome("reroute_ocr")
                slot = acquire_ocr_slot(doc.firm_id, token)
                if slot is None:
                    job.attempt -= 1
                    job.deferrals += 1
                    if job.deferrals > s.ocr_max_defer:
                        raise PermanentError("OCR capacity for this firm stayed saturated; try again later.", code="ocr_capacity")
                    job.status = QUEUED
                    doc.extraction_status = QUEUED
                    db.commit()
                    return Outcome("deferred", countdown=10)
            out = pipeline.extract(data, doc.content_type, plan)
            persist_extraction(db, doc, out)
            job.status, job.finished_at, job.lease_expires_at = READY, _now(), None
            job.error_class = job.error_message = None
            doc.error_stage = doc.error_code = doc.error_message = None
            db.commit()
        except Exception as exc:  # noqa: BLE001
            if not isinstance(exc, (PermanentError,) + TRANSIENT_TYPES):
                log(logger, "unexpected_extraction_error", document_id=str(document_id), error=type(exc).__name__)
                logger.exception("extraction_unexpected")
            return _handle_exception(db, doc, job, "extraction", exc)
        finally:
            release_ocr_slot(slot, token)
        log(logger, "extraction_done", document_id=str(doc.id), pages=doc.page_count, doc_type=doc.doc_type)
    dispatch.enqueue_indexing(document_id)
    return Outcome("done")


# ------------------------------------------------------------------ indexing stage
def run_indexing_stage(document_id: uuid.UUID) -> Outcome:
    s = get_settings()
    with db_session() as db:
        doc = db.get(Document, document_id)
        if doc is None:
            return Outcome("skipped", detail="document_missing")
        if doc.indexing_status == READY:
            return Outcome("skipped", detail="already_indexed")
        if doc.extraction_status != READY:
            return Outcome("skipped", detail="extraction_not_ready")
        if doc.indexing_status == FAILED:
            return Outcome("skipped", detail="failed_needs_explicit_retry")
        job = _claim_job(db, doc, "indexing")
        if job is None:
            db.rollback()
            return Outcome("skipped", detail="claimed_elsewhere")
        job.attempt += 1
        job.status, job.started_at = PROCESSING, _now()
        job.lease_expires_at = _now() + timedelta(seconds=s.job_lease_seconds)
        doc.indexing_status = PROCESSING
        db.commit()
        try:
            _maybe_inject_fault(doc.id, "indexing")
            index_document_content(db, doc)  # flips READY + bumps index_version, still uncommitted
            job.status, job.finished_at, job.lease_expires_at = READY, _now(), None
            job.error_class = job.error_message = None
            doc.error_stage = doc.error_code = doc.error_message = None
            db.commit()  # <- document becomes searchable exactly here
        except Exception as exc:  # noqa: BLE001
            if not isinstance(exc, (PermanentError,) + TRANSIENT_TYPES):
                logger.exception("indexing_unexpected")
            return _handle_exception(db, doc, job, "indexing", exc)
        log(logger, "indexing_done", document_id=str(doc.id))
    return Outcome("done")


# ------------------------------------------------------------------ sweeper (recovery after worker loss / lost messages)
def sweep_stale_jobs() -> dict:
    s = get_settings()
    now = _now()
    recovered = requeued = failed = 0
    with db_session() as db:
        stale = db.scalars(select(ProcessingJob).where(ProcessingJob.status == PROCESSING,
                                                       ProcessingJob.lease_expires_at < now).with_for_update(skip_locked=True)).all()
        to_send: list[tuple[str, uuid.UUID, str]] = []
        for job in stale:
            doc = db.get(Document, job.document_id)
            if doc is None:
                continue
            if job.attempt >= job.max_attempts:
                _fail(db, doc, job, job.stage, "worker_lost", "The worker processing this document stopped responding and the retry limit was reached.")
                failed += 1
            else:
                job.status, job.lease_expires_at = QUEUED, None
                job.error_class, job.error_message = "worker_lost", "Worker stopped responding; re-queued."
                if job.stage == "extraction":
                    doc.extraction_status = QUEUED
                else:
                    doc.indexing_status = QUEUED
                to_send.append((job.stage, doc.id, doc.content_type))
                recovered += 1
        # QUEUED but the message was lost (Redis flushed / enqueue failed): re-send
        cutoff = now - timedelta(minutes=3)
        for doc in db.scalars(select(Document).where(Document.updated_at < cutoff)).all():
            if doc.extraction_status == QUEUED:
                to_send.append(("extraction", doc.id, doc.content_type)); requeued += 1
            elif doc.extraction_status == READY and doc.indexing_status == QUEUED:
                to_send.append(("indexing", doc.id, doc.content_type)); requeued += 1
        db.commit()
    for stage, doc_id, ctype in to_send:
        if stage == "extraction":
            dispatch.enqueue_extraction(doc_id, is_image=ctype != "application/pdf")
        else:
            dispatch.enqueue_indexing(doc_id)
    return {"recovered": recovered, "requeued": requeued, "failed": failed}
