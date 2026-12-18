import logging
import time
from functools import lru_cache
from typing import Protocol

from pydantic import BaseModel, Field

from app.core.config import get_settings

logger = logging.getLogger(__name__)
_sleep = time.sleep  # indirection so tests do not really wait


class Claim(BaseModel):
    text: str
    evidence: list[str] = Field(default_factory=list, description="evidence ids such as E1")


class Conflict(BaseModel):
    summary: str
    evidence: list[str] = Field(default_factory=list)


class LLMAnswer(BaseModel):
    found: bool
    answer: str
    claims: list[Claim] = Field(default_factory=list)
    conflicts: list[Conflict] = Field(default_factory=list)
    limitations: str | None = None


class LLMUnavailable(Exception):
    pass


class LLMProvider(Protocol):
    name: str

    def generate(self, system: str, prompt: str) -> LLMAnswer: ...


_TRANSIENT_CODES = {429, 500, 502, 503, 504}


def _status_code(e: Exception) -> int | None:
    code = getattr(e, "code", None) or getattr(e, "status_code", None)
    return code if isinstance(code, int) else None


class GeminiProvider:
    """Gemini with bounded retries on transient errors (429/5xx) and an automatic fallback model.

    A busy model (503 "high demand") is common; the answer path must not fail on the first spike. Order: `model` x attempts, then
    `fallback_model` x attempts, all inside one overall time budget so a chat request can never hang.
    Non-transient errors (auth, bad request, model not found) skip straight to the fallback without waiting."""

    name = "gemini"

    def __init__(self, api_key: str, model: str, timeout_s: int, fallback_model: str | None = None,
                 attempts: int = 2, budget_s: int = 60):
        from google import genai

        self.model = model
        self.fallback_model = fallback_model if fallback_model and fallback_model != model else None
        self.timeout_s = timeout_s
        self.attempts = max(1, attempts)
        self.budget_s = budget_s
        self.client = genai.Client(api_key=api_key)

    def _call(self, model: str, system: str, prompt: str, timeout_s: float) -> str:
        from google.genai import types

        resp = self.client.models.generate_content(
            model=model, contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=system, temperature=0.0, response_mime_type="application/json",
                response_schema=LLMAnswer, http_options=types.HttpOptions(timeout=int(timeout_s * 1000))))
        return resp.text

    def generate(self, system: str, prompt: str) -> LLMAnswer:
        deadline = time.monotonic() + self.budget_s
        last: Exception | None = None
        for model in [self.model] + ([self.fallback_model] if self.fallback_model else []):
            for attempt in range(1, self.attempts + 1):
                remaining = deadline - time.monotonic()
                if remaining <= 1:
                    break
                try:
                    text = self._call(model, system, prompt, min(self.timeout_s, remaining))
                except Exception as e:  # noqa: BLE001 - network, quota, auth, model-not-found
                    last = e
                    code = _status_code(e)
                    logger.warning("gemini_call_failed", extra={"ctx": {
                        "model": model, "attempt": attempt, "status": code, "error": type(e).__name__}})
                    if code is not None and code not in _TRANSIENT_CODES:
                        break  # retrying the same model cannot help; try the fallback
                    if attempt < self.attempts:
                        _sleep(min(1.5 * attempt, max(0.0, deadline - time.monotonic() - 1)))
                    continue
                try:
                    out = LLMAnswer.model_validate_json(text)
                except Exception as e:  # noqa: BLE001
                    raise ValueError(f"model returned invalid structured output: {type(e).__name__}") from e
                if model != self.model:
                    logger.warning("gemini_fallback_used", extra={"ctx": {"model": model}})
                return out
        e = last or TimeoutError("LLM time budget exhausted")
        raise LLMUnavailable(f"{type(e).__name__}: {str(e)[:200]}") from e


@lru_cache
def _default() -> LLMProvider | None:
    s = get_settings()
    if not s.gemini_api_key:
        return None
    return GeminiProvider(s.gemini_api_key, s.gemini_model, s.llm_timeout_seconds, fallback_model=s.gemini_fallback_model,
                          attempts=s.llm_attempts_per_model, budget_s=s.llm_total_budget_seconds)


def get_llm() -> LLMProvider | None:
    """Overridable in tests via app.dependency_overrides / monkeypatch."""
    return _default()
