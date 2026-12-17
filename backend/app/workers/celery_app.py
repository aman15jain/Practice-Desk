from celery import Celery
from kombu import Queue

from app.core.config import get_settings

s = get_settings()

celery_app = Celery("practicedesk", broker=s.redis_url, backend=None, include=["app.workers.tasks"])
celery_app.conf.update(
    task_acks_late=True,                 # message re-delivered if the worker dies mid-task
    task_reject_on_worker_lost=True,
    worker_prefetch_multiplier=1,        # fair dispatch: no worker hoards a firm's backlog
    task_track_started=True,
    broker_connection_retry_on_startup=True,
    broker_transport_options={"visibility_timeout": s.job_lease_seconds * 3},
    task_default_queue="extract_native",
    task_queues=(Queue("extract_native"), Queue("extract_ocr"), Queue("index")),
    task_routes={"app.workers.tasks.index_document": {"queue": "index"}},
    beat_schedule={
        "sweep-stale-jobs": {"task": "app.workers.tasks.sweep_stale_jobs", "schedule": 60.0},
    },
    timezone="UTC",
)
