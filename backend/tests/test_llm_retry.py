"""GeminiProvider retry + fallback behaviour, with a scripted fake client (no network)."""
import pytest

from app.services.rag import llm as llm_mod
from app.services.rag.llm import GeminiProvider, LLMUnavailable

GOOD = '{"found": true, "answer": "NST-441", "claims": [], "conflicts": []}'


class Err(Exception):
    def __init__(self, code):
        super().__init__(f"{code} error")
        self.code = code


def provider(script, fallback="fb-model", attempts=2):
    """script: dict model -> list of outcomes (Exception to raise, or str to return); consumed in order."""
    p = GeminiProvider.__new__(GeminiProvider)
    p.model, p.fallback_model, p.timeout_s, p.attempts, p.budget_s = "primary", fallback, 30, attempts, 60
    p.calls = []

    def _call(model, system, prompt, timeout_s):
        p.calls.append(model)
        out = script[model].pop(0)
        if isinstance(out, Exception):
            raise out
        return out
    p._call = _call
    return p


@pytest.fixture(autouse=True)
def _nosleep(monkeypatch):
    monkeypatch.setattr(llm_mod, "_sleep", lambda s: None)


def test_retries_transient_503_then_succeeds_on_same_model():
    p = provider({"primary": [Err(503), GOOD]})
    assert p.generate("s", "q").answer == "NST-441"
    assert p.calls == ["primary", "primary"]


def test_falls_back_to_second_model_after_primary_keeps_failing():
    p = provider({"primary": [Err(503), Err(503)], "fb-model": [GOOD]})
    assert p.generate("s", "q").found is True
    assert p.calls == ["primary", "primary", "fb-model"]


def test_non_transient_error_skips_retries_and_uses_fallback():
    p = provider({"primary": [Err(404)], "fb-model": [GOOD]})
    p.generate("s", "q")
    assert p.calls == ["primary", "fb-model"]


def test_all_models_failing_raises_llm_unavailable():
    p = provider({"primary": [Err(503), Err(503)], "fb-model": [Err(503), Err(503)]})
    with pytest.raises(LLMUnavailable):
        p.generate("s", "q")
    assert p.calls == ["primary", "primary", "fb-model", "fb-model"]


def test_no_fallback_configured():
    p = provider({"primary": [Err(503), Err(503)]}, fallback=None)
    with pytest.raises(LLMUnavailable):
        p.generate("s", "q")
    assert p.calls == ["primary", "primary"]


def test_invalid_structured_output_is_not_retried():
    p = provider({"primary": ["not json"]})
    with pytest.raises(ValueError):
        p.generate("s", "q")
    assert p.calls == ["primary"]
