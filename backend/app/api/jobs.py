import uuid

import redis
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import access_service
from app.core.config import get_settings
from app.core.errors import AppError, NotFound
from app.db.session import get_db
from app.models import ProcessingJob
from app.schemas.api import JobOut
from app.services.access import AccessService

router = APIRouter(prefix="/api", tags=["jobs"])


def _job_out(j: ProcessingJob) -> JobOut:
    return JobOut(id=j.id, document_id=j.document_id, client_id=j.client_id, stage=j.stage, status=j.status,
                  attempt=j.attempt, max_attempts=j.max_attempts, error_class=j.error_class,
                  error_message=j.error_message, started_at=j.started_at, finished_at=j.finished_at,
                  created_at=j.created_at)


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(job_id: uuid.UUID, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    j = db.get(ProcessingJob, job_id)
    if j is None:
        raise NotFound("Job not found")
    acc.client_access(j.client_id)
    return _job_out(j)


@router.get("/clients/{client_id}/jobs", response_model=list[JobOut])
def client_jobs(client_id: uuid.UUID, document_id: uuid.UUID | None = None,
                acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    acc.client_access(client_id)
    q = select(ProcessingJob).where(ProcessingJob.client_id == client_id)
    if document_id:
        q = q.where(ProcessingJob.document_id == document_id)
    return [_job_out(j) for j in db.scalars(q.order_by(ProcessingJob.created_at.desc()).limit(100))]


class FaultIn(BaseModel):
    document_id: uuid.UUID
    stage: str = Field(pattern="^(extraction|indexing)$")
    failures: int = Field(ge=1, le=5)


@router.post("/jobs/debug/fault", status_code=202)
def inject_fault(body: FaultIn, acc: AccessService = Depends(access_service), db: Session = Depends(get_db)):
    """Demo/test only (ENABLE_FAULT_INJECTION=true). Makes the next N attempts of a stage raise a
    transient error so safe retry can be demonstrated on a real worker."""
    s = get_settings()
    if not s.enable_fault_injection:
        raise NotFound("Not found")
    from app.models import Document
    doc = db.get(Document, body.document_id)
    if doc is None:
        raise NotFound("Document not found")
    acc.client_access(doc.client_id, manage=True)
    redis.Redis.from_url(s.redis_url).set(f"pd:fault:{doc.id}:{body.stage}", body.failures, ex=3600)
    return {"document_id": str(doc.id), "stage": body.stage, "failures": body.failures}
