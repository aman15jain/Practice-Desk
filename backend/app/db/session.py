from contextlib import contextmanager

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

_engine = None
_SessionLocal = None


def make_engine(*, pooled: bool = True):
    """One place that decides pool size, recycling and pooler compatibility (used by the app, workers and Alembic)."""
    s = get_settings()
    kwargs: dict = {"pool_pre_ping": True}
    if pooled:
        kwargs.update(pool_size=s.db_pool_size, max_overflow=s.db_max_overflow, pool_recycle=s.db_pool_recycle_seconds,
                      pool_timeout=s.db_pool_timeout_seconds)
    else:
        from sqlalchemy.pool import NullPool
        kwargs["poolclass"] = NullPool
    if s.uses_transaction_pooler:
        kwargs["connect_args"] = {"prepare_threshold": None}  # psycopg3: never PREPARE behind a transaction pooler
    return create_engine(s.database_url, **kwargs)


def get_engine():
    global _engine, _SessionLocal
    if _engine is None:
        _engine = make_engine()
        _SessionLocal = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def session_factory() -> sessionmaker:
    get_engine()
    return _SessionLocal


def get_db():
    """FastAPI dependency: one session per request."""
    db = session_factory()()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def db_session():
    """Standalone session for workers/scripts. Caller commits explicitly."""
    db: Session = session_factory()()
    try:
        yield db
    finally:
        db.close()
