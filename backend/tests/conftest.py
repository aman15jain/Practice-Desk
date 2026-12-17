"""Test harness.

REAL: PostgreSQL+pgvector (database `practicedesk_test`, built by the Alembic migration), Redis (db 15),
      PyMuPDF/Tesseract/OpenCV, sentence-transformers, storage on a temp dir, FastAPI via TestClient.
STUBBED (and labelled so): the Celery broker transport (`dispatch.send` records task messages and the
      `Worker` fixture executes the real stage functions) and the Gemini LLM (FakeLLM in chat tests only).
"""
import os
import shutil
import tempfile
import uuid
from pathlib import Path

import pytest

TEST_DB = "practicedesk_test"
_base = os.environ.get("DATABASE_URL", "postgresql+psycopg://practicedesk:practicedesk@db:5432/practicedesk")
ADMIN_URL = _base.rsplit("/", 1)[0] + "/postgres"
os.environ["DATABASE_URL"] = _base.rsplit("/", 1)[0] + f"/{TEST_DB}"
os.environ["REDIS_URL"] = os.environ.get("REDIS_URL", "redis://redis:6379/0").rsplit("/", 1)[0] + "/15"
os.environ["STORAGE_DIR"] = tempfile.mkdtemp(prefix="pd-test-storage-")
os.environ["ENABLE_FAULT_INJECTION"] = "true"
os.environ["GEMINI_API_KEY"] = ""
os.environ["JWT_SECRET"] = "test-secret-test-secret-test-secret-123"
os.environ["RETRY_BACKOFF_BASE_SECONDS"] = "0"

from sqlalchemy import create_engine, text  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

FIXTURE_DIRS = [Path(os.environ.get("FIXTURES_DIR", "/fixtures")), Path(__file__).resolve().parents[2] / "fixtures"]


def fixture_path(rel: str) -> Path:
    for d in FIXTURE_DIRS:
        if (d / rel).exists():
            return d / rel
    raise FileNotFoundError(rel)


@pytest.fixture(scope="session", autouse=True)
def _database():
    eng = create_engine(ADMIN_URL, isolation_level="AUTOCOMMIT")
    with eng.connect() as c:
        c.execute(text(f"DROP DATABASE IF EXISTS {TEST_DB} WITH (FORCE)"))
        c.execute(text(f"CREATE DATABASE {TEST_DB}"))
    from alembic import command
    from alembic.config import Config

    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "migrations"))
    command.upgrade(cfg, "head")  # also validates the migration itself
    yield
    from app.db.session import get_engine
    get_engine().dispose()
    shutil.rmtree(os.environ["STORAGE_DIR"], ignore_errors=True)


@pytest.fixture(scope="module", autouse=True)
def _clean(_database):
    from app.db.session import get_engine
    import redis

    with get_engine().begin() as c:
        names = [r[0] for r in c.execute(text("select tablename from pg_tables where schemaname='public' and tablename<>'alembic_version'"))]
        c.execute(text("TRUNCATE " + ",".join(names) + " RESTART IDENTITY CASCADE"))
    redis.Redis.from_url(os.environ["REDIS_URL"]).flushdb()
    yield


@pytest.fixture
def sent(monkeypatch):
    """Capture broker messages instead of publishing them."""
    from app.workers import dispatch

    box: list[tuple[str, list, str]] = []
    monkeypatch.setattr(dispatch, "send", lambda task, args, queue, countdown=None: box.append((task, list(args), queue)))
    return box


class Worker:
    """Executes captured task messages with the REAL stage functions (what Celery would call)."""

    def __init__(self, sent):
        self.sent = sent
        self.outcomes: list = []

    def run(self, max_steps: int = 50):
        from app.services import jobs

        steps = 0
        while self.sent and steps < max_steps:
            task, args, queue = self.sent.pop(0)
            doc_id = uuid.UUID(args[0])
            if task.endswith("extract_document"):
                out = jobs.run_extraction_stage(doc_id, on_ocr_queue=(len(args) > 1 and args[1]) or queue == "extract_ocr")
            elif task.endswith("index_document"):
                out = jobs.run_indexing_stage(doc_id)
            else:
                continue
            self.outcomes.append((task.rsplit(".", 1)[1], str(doc_id), out.action, out.detail))
            if out.action in ("retry", "deferred"):  # Celery would redeliver after the countdown
                self.sent.append((task, args, queue))
            steps += 1
        return self.outcomes


@pytest.fixture
def worker(sent):
    return Worker(sent)


@pytest.fixture(scope="module")
def api():
    from app.main import app
    with TestClient(app) as c:
        yield c


class World:
    """Small helper for building users/firms/clients through the real API."""

    def __init__(self, api):
        self.api = api

    def signup(self, name: str, firm: str | None = None, invite: str | None = None, email: str | None = None):
        email = email or f"{name.lower().replace(' ', '.')}.{uuid.uuid4().hex[:6]}@example.com"
        r = self.api.post("/api/auth/register", json={"email": email, "password": "CorrectHorse#99", "full_name": name,
                                                       "firm_name": firm, "invite_token": invite})
        assert r.status_code == 201, r.text
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        me = self.api.get("/api/auth/me", headers=h).json()
        return {"h": h, "email": email, "me": me, "id": me["user"]["id"],
                "firm_id": me["firms"][0]["firm"]["id"] if me["firms"] else None}

    def client(self, owner, name: str):
        r = self.api.post("/api/clients", headers=owner["h"], json={"firm_id": owner["firm_id"], "name": name})
        assert r.status_code == 201, r.text
        return r.json()

    def upload(self, user, client_id, *paths_or_bytes, names=None):
        files = []
        for i, p in enumerate(paths_or_bytes):
            if isinstance(p, (bytes, bytearray)):
                files.append(("files", ((names or [])[i] if names else f"f{i}.pdf", bytes(p), "application/pdf")))
            else:
                p = Path(p)
                files.append(("files", (p.name, p.read_bytes(), "application/octet-stream")))
        return self.api.post(f"/api/clients/{client_id}/documents/upload", headers=user["h"], files=files)

    def upload_fixture(self, user, client_id, rel: str):
        r = self.upload(user, client_id, fixture_path(rel))
        assert r.status_code == 202, r.text
        return r.json()["results"][0]


@pytest.fixture
def world(api):
    return World(api)


def tesseract_available() -> bool:
    return shutil.which("tesseract") is not None


needs_tesseract = pytest.mark.skipif(not tesseract_available(), reason="Tesseract not installed in this environment (skipped, NOT passed)")
