"""Evaluation settings: disabled by default, fail fast when enabled without credentials."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.evaluation.factory import build_evaluator, evaluator_identity
from app.evaluation.llm_judge import LLMJudge

BASE = {"secret_key": "s" * 40}


def make(**kw) -> Settings:
    return Settings(**BASE, **kw)  # type: ignore[arg-type]


def test_disabled_by_default(monkeypatch):
    for var in ("EVALUATION_ENABLED", "EVALUATOR_MODEL", "EVALUATOR_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    s = Settings(_env_file=None, **BASE)  # type: ignore[call-arg, arg-type]
    assert s.evaluation_enabled is False
    assert build_evaluator(s) is None


@pytest.mark.parametrize(
    "kw",
    [
        {"evaluation_enabled": True},
        {"evaluation_enabled": True, "evaluator_model": "gemini-x"},
        {"evaluation_enabled": True, "evaluator_api_key": "k"},
        {"evaluation_enabled": True, "evaluator_model": "gemini-x", "evaluator_api_key": ""},
    ],
)
def test_enabled_requires_model_and_key(kw):
    with pytest.raises(ValidationError) as exc:
        make(**kw)
    assert "EVALUATION_ENABLED=true requires" in str(exc.value)


def test_api_key_is_secret():
    s = make(evaluation_enabled=True, evaluator_model="gemini-x", evaluator_api_key="sekrit-123")
    assert "sekrit-123" not in repr(s)


@pytest.mark.parametrize(
    "kw",
    [
        {"evaluation_sample_rate": 1.5},
        {"evaluation_sample_rate": -0.1},
        {"evaluation_max_attempts": 0},
        {"evaluation_max_attempts": 11},
        {"evaluator_model": "../../etc/passwd"},
        {"evaluator_model": "gemini?key=x"},
        {"evaluator_provider": "openai"},
    ],
)
def test_invalid_values_rejected(kw):
    with pytest.raises(ValidationError):
        make(**kw)


def test_model_prefix_stripped_and_evaluator_built():
    s = make(evaluation_enabled=True, evaluator_model="models/gemini-x", evaluator_api_key="k")
    assert s.evaluator_model == "gemini-x"
    ev = build_evaluator(s)
    assert isinstance(ev, LLMJudge)
    assert (ev.evaluator_name, ev.evaluator_version) == evaluator_identity(s)
    ev.provider.close()  # type: ignore[attr-defined]
