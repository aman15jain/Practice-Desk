"""Thin seam between API and Celery. Only ids cross the queue (never file bytes or text).
Tests replace `send` to capture dispatches without a broker."""
import logging
import uuid

from app.core.logging import log

logger = logging.getLogger(__name__)


def send(task_name: str, args: list, queue: str, countdown: int | None = None) -> None:
    from app.workers.celery_app import celery_app

    celery_app.send_task(task_name, args=args, queue=queue, countdown=countdown)


def enqueue_extraction(document_id: uuid.UUID, *, is_image: bool = False, countdown: int | None = None) -> bool:
    queue = "extract_ocr" if is_image else "extract_native"
    return _safe_send("app.workers.tasks.extract_document", [str(document_id)], queue, countdown)


def enqueue_indexing(document_id: uuid.UUID, countdown: int | None = None) -> bool:
    return _safe_send("app.workers.tasks.index_document", [str(document_id)], "index", countdown)


def _safe_send(task: str, args: list, queue: str, countdown: int | None) -> bool:
    """A failed enqueue must not fail the upload: the document stays QUEUED in Postgres and the
    sweeper re-dispatches it."""
    try:
        send(task, args, queue, countdown)
        return True
    except Exception:  # noqa: BLE001
        logger.exception("enqueue_failed", extra={"ctx": {"task": task, "args": args}})
        return False
