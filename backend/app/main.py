import os
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api import auth, chat, clients, documents, exports, firms, health, jobs, search
from app.core.config import get_settings
from app.core.errors import install_error_handlers
from app.core.logging import configure_logging


@asynccontextmanager
async def lifespan(_: FastAPI):
    configure_logging()
    yield


def _check_production_settings(s) -> None:
    """Refuse to boot a production deployment with development defaults (fail closed, not open)."""
    if s.env.lower() != "production":
        return
    problems = []
    if s.jwt_secret in ("change-me-in-env",) or s.jwt_secret.startswith(("dev-only", "change-me")) or len(s.jwt_secret) < 32:
        problems.append("JWT_SECRET must be a random value of at least 32 characters")
    if s.enable_fault_injection:
        problems.append("ENABLE_FAULT_INJECTION must be false")
    if s.storage_backend == "local" and not os.environ.get("ALLOW_LOCAL_STORAGE"):
        problems.append("STORAGE_BACKEND=local is not durable on ephemeral hosts; use s3 (or set ALLOW_LOCAL_STORAGE=true for a persistent disk)")
    if problems:
        raise RuntimeError("Unsafe production configuration: " + "; ".join(problems))


def create_app() -> FastAPI:
    s = get_settings()
    _check_production_settings(s)
    app = FastAPI(title="Practice Desk API", version="1.0.0", lifespan=lifespan)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=s.cors_origin_list,
        allow_credentials=False,  # bearer tokens, no cookies
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition"],
    )
    install_error_handlers(app)
    for r in (health.router, auth.router, firms.router, clients.router, documents.router,
              jobs.router, chat.router, search.router, exports.router):
        app.include_router(r)
    return app


app = create_app()
