"""Evaluator and judge-provider interfaces.

``JudgeProvider`` is the seam for LLM vendors (Gemini today); ``Evaluator`` turns one span's
input/output into exactly four dimension scores. Workers depend only on these protocols, so tests
use a fake provider and no real LLM is ever called.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from app.models.enums import EvaluationDimension

DIMENSIONS: tuple[EvaluationDimension, ...] = tuple(EvaluationDimension)


class ProviderError(Exception):
    """A judge provider call failed.

    ``retryable`` is true for transient failures (timeouts, connection errors, 429, 5xx); the
    caller may try again later (each try is a new, counted attempt). Messages never contain the
    API key or the evaluated text.
    """

    def __init__(self, message: str, *, retryable: bool) -> None:
        super().__init__(message)
        self.retryable = retryable


class InvalidJudgeOutput(Exception):
    """The judge answered, but not with the strict JSON object we asked for."""


@dataclass(frozen=True)
class JudgeRequest:
    system_instruction: str  # trusted: written by us, sent in the provider's system slot
    user_content: str  # contains the untrusted span text, fenced and JSON-encoded
    response_schema: dict[str, Any]  # JSON schema the provider must constrain its output to


class JudgeProvider(Protocol):
    name: str  # e.g. "gemini"
    model: str

    def generate(self, request: JudgeRequest) -> str:
        """Return the model's raw text answer. Raise ``ProviderError`` on failure."""
        ...


@dataclass(frozen=True)
class EvaluationInput:
    input_text: str  # the instruction / prompt the LLM received
    output_text: str  # the LLM's response being judged


@dataclass(frozen=True)
class DimensionResult:
    dimension: EvaluationDimension
    score: float  # normalised to 0..1
    raw_score: int  # judge's 1..5 rating
    rationale: str


@dataclass(frozen=True)
class EvaluationResult:
    results: tuple[DimensionResult, ...]  # exactly one per allowed dimension


class Evaluator(Protocol):
    @property
    def evaluator_name(self) -> str: ...

    @property
    def evaluator_version(self) -> str: ...

    def evaluate(self, item: EvaluationInput) -> EvaluationResult:
        """Exactly ONE provider call. Raises ``ProviderError`` or ``InvalidJudgeOutput``."""
        ...
