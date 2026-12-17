import uuid

from app.core.logging import configure_logging
from app.services import jobs
from app.workers.celery_app import celery_app

configure_logging()


@celery_app.task(bind=True, name="app.workers.tasks.extract_document", max_retries=None)
def extract_document(self, document_id: str, on_ocr_queue: bool = False):
    """Retry bounds live in the DB (attempt/max_attempts), not in Celery, so they survive restarts."""
    out = jobs.run_extraction_stage(uuid.UUID(document_id), on_ocr_queue)
    if out.action in ("retry", "deferred"):
        raise self.retry(countdown=out.countdown, queue="extract_ocr" if on_ocr_queue else "extract_native")
    return out.action


@celery_app.task(bind=True, name="app.workers.tasks.index_document", max_retries=None)
def index_document(self, document_id: str):
    out = jobs.run_indexing_stage(uuid.UUID(document_id))
    if out.action == "retry":
        raise self.retry(countdown=out.countdown)
    return out.action


@celery_app.task(name="app.workers.tasks.sweep_stale_jobs")
def sweep_stale_jobs():
    return jobs.sweep_stale_jobs()
