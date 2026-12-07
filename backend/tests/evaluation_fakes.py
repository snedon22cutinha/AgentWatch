"""Fake judge provider for tests: records every call, never touches the network."""

from __future__ import annotations

import json
import threading
from collections.abc import Callable
from typing import Any

from app.evaluation.base import JudgeRequest

DIMS = ("relevance", "clarity", "completeness", "instruction_following")


def judge_json(**scores: int) -> str:
    """A valid judge answer; unspecified dimensions get 4."""
    return json.dumps({d: {"score": scores.get(d, 4), "rationale": f"{d} rationale"} for d in DIMS})


class FakeProvider:
    name = "gemini"

    def __init__(
        self,
        answers: list[str | Exception] | Callable[[JudgeRequest], str] | None = None,
        model: str = "gemini-test",
    ) -> None:
        self.model = model
        self._answers = answers if answers is not None else [judge_json()]
        self.requests: list[JudgeRequest] = []
        self._lock = threading.Lock()

    @property
    def calls(self) -> int:
        return len(self.requests)

    def generate(self, request: JudgeRequest) -> str:
        with self._lock:
            self.requests.append(request)
            n = len(self.requests)
        if callable(self._answers):
            return self._answers(request)
        answer: Any = self._answers[min(n - 1, len(self._answers) - 1)]
        if isinstance(answer, Exception):
            raise answer
        return str(answer)
