import redis
from fastapi import APIRouter
from sqlalchemy import text

from app.core.config import get_settings
from app.db.session import get_engine

router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("")
def health():
    """Liveness + dependency check. Used by Docker/Render health checks."""
    s = get_settings()
    checks: dict[str, str] = {}
    try:
        with get_engine().connect() as c:
            c.execute(text("select 1"))
            ext = c.execute(text("select 1 from pg_extension where extname='vector'")).first()
            checks["pgvector"] = "ok" if ext else "missing"
        checks["database"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["database"] = f"error: {type(e).__name__}"
    try:
        redis.Redis.from_url(s.redis_url, socket_connect_timeout=2).ping()
        checks["redis"] = "ok"
    except Exception as e:  # noqa: BLE001
        checks["redis"] = f"error: {type(e).__name__}"
    ok = checks.get("database") == "ok" and checks.get("redis") == "ok"
    return {"status": "ok" if ok else "degraded", "checks": checks,
            "llm_configured": bool(s.gemini_api_key)}


@router.get("/worker")
def worker_health():
    """Pings Celery workers (may take up to 1s)."""
    from app.workers.celery_app import celery_app

    replies = celery_app.control.ping(timeout=1.0)
    return {"workers": len(replies), "status": "ok" if replies else "no_workers"}
