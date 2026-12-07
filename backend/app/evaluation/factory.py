"""Build the configured evaluator from settings (``None`` when evaluation is disabled)."""

from __future__ import annotations

from app.core.config import Settings
from app.evaluation.base import Evaluator
from app.evaluation.gemini import GeminiProvider
from app.evaluation.llm_judge import JUDGE_PROMPT_VERSION, LLMJudge


def evaluator_identity(settings: Settings) -> tuple[str, str]:
    """(evaluator name, version) recorded on runs, without building a provider."""
    return (
        f"llm_judge:{settings.evaluator_provider}:{settings.evaluator_model}"[:120],
        JUDGE_PROMPT_VERSION,
    )


def build_evaluator(settings: Settings) -> Evaluator | None:
    if not settings.evaluation_enabled:
        return None
    assert settings.evaluator_model and settings.evaluator_api_key  # enforced by Settings
    if settings.evaluator_provider == "gemini":
        provider = GeminiProvider(
            settings.evaluator_api_key.get_secret_value(),
            settings.evaluator_model,
            timeout=settings.evaluator_timeout_seconds,
        )
        return LLMJudge(provider, max_chars=settings.evaluation_max_chars)
    raise ValueError(f"unsupported evaluator provider: {settings.evaluator_provider}")
