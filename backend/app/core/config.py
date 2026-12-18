from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    env: str = "development"
    database_url: str = "postgresql+psycopg://practicedesk:practicedesk@db:5432/practicedesk"
    redis_url: str = "redis://redis:6379/0"
    cors_origins: str = "http://localhost:5173"

    # database pool (per process). Keep small: Supabase/Render pooled connections are limited.
    db_pool_size: int = 5
    db_max_overflow: int = 5
    db_pool_recycle_seconds: int = 1800
    db_pool_timeout_seconds: int = 30

    # auth
    jwt_secret: str = "change-me-in-env"
    jwt_algorithm: str = "HS256"
    access_token_minutes: int = 60 * 8

    # storage
    storage_backend: str = "local"  # local | s3
    storage_dir: str = "/data/storage"
    s3_endpoint_url: str | None = None
    s3_bucket: str | None = None
    s3_access_key: str | None = None
    s3_secret_key: str | None = None
    s3_region: str = "auto"

    # upload limits (documented in README)
    max_upload_mb: int = 25
    max_pages_per_document: int = 60
    max_pdfs_per_client: int = 50
    max_images_per_client: int = 50
    max_files_per_batch: int = 20

    # processing
    max_job_attempts: int = 3
    retry_backoff_base_seconds: int = 5
    job_lease_seconds: int = 300
    ocr_dpi: int = 300
    ocr_min_word_confidence: float = 60.0
    ocr_page_review_confidence: float = 65.0
    native_min_chars_for_text_page: int = 40
    ocr_slots_per_firm: int = 2
    ocr_max_defer: int = 120
    enable_fault_injection: bool = False

    # retrieval
    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_dim: int = 384
    retrieval_top_k: int = 6
    retrieval_candidates: int = 30
    min_vector_similarity: float = 0.28
    cache_ttl_seconds: int = 900

    # llm
    gemini_api_key: str | None = Field(default=None)
    gemini_model: str = "gemini-3.5-flash-lite"
    llm_timeout_seconds: int = 45
    # Used when the primary model keeps failing (503 overload, 404 not available to this key, ...). Empty/same as primary = none.
    gemini_fallback_model: str | None = "gemini-3.1-flash-lite"
    llm_attempts_per_model: int = 2
    llm_total_budget_seconds: int = 60

    seed_demo_password: str = "DemoPass#2026"

    @field_validator("database_url")
    @classmethod
    def _driver(cls, v: str) -> str:
        """Hosts (Render, Supabase, Heroku) hand out postgres:// or postgresql:// URLs; we use the psycopg 3 driver.
        Remote databases (anything that is not the local compose service / localhost) get sslmode=require unless the
        URL already chooses one, so credentials and data are never sent in clear text."""
        for prefix in ("postgres://", "postgresql://"):
            if v.startswith(prefix):
                v = "postgresql+psycopg://" + v[len(prefix):]
        if v.startswith("postgresql+psycopg://") and "sslmode=" not in v:
            host = v.split("@")[-1].split("/")[0].split(":")[0].split("?")[0]
            if host not in ("db", "localhost", "127.0.0.1", "postgres", "host.docker.internal"):
                v += ("&" if "?" in v else "?") + "sslmode=require"
        return v

    @property
    def uses_transaction_pooler(self) -> bool:
        """Supabase/pgbouncer transaction pooling (port 6543) cannot keep server-side prepared statements."""
        return ":6543/" in self.database_url

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
