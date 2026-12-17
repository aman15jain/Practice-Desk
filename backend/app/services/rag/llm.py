import logging
from functools import lru_cache
from typing import Protocol

from pydantic import BaseModel, Field

from app.core.config import get_settings

logger = logging.getLogger(__name__)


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


class GeminiProvider:
    name = "gemini"

    def __init__(self, api_key: str, model: str, timeout_s: int):
        from google import genai

        self.model = model
        self.timeout_s = timeout_s
        self.client = genai.Client(api_key=api_key)

    def generate(self, system: str, prompt: str) -> LLMAnswer:
        from google.genai import types

        try:
            resp = self.client.models.generate_content(
                model=self.model, contents=prompt,
                config=types.GenerateContentConfig(
                    system_instruction=system, temperature=0.0, response_mime_type="application/json",
                    response_schema=LLMAnswer, http_options=types.HttpOptions(timeout=self.timeout_s * 1000)))
        except Exception as e:  # noqa: BLE001 - network, quota, auth, model-not-found: all "unavailable"
            logger.warning("gemini_call_failed", extra={"ctx": {"error": type(e).__name__}})
            raise LLMUnavailable(f"{type(e).__name__}: {str(e)[:200]}") from e
        try:
            return LLMAnswer.model_validate_json(resp.text)
        except Exception as e:  # noqa: BLE001
            raise ValueError(f"model returned invalid structured output: {type(e).__name__}") from e


@lru_cache
def _default() -> LLMProvider | None:
    s = get_settings()
    if not s.gemini_api_key:
        return None
    return GeminiProvider(s.gemini_api_key, s.gemini_model, s.llm_timeout_seconds)


def get_llm() -> LLMProvider | None:
    """Overridable in tests via app.dependency_overrides / monkeypatch."""
    return _default()
