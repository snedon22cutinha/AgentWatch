"""Gemini provider over a mocked HTTP transport: request shape, error mapping, no key leaks."""

from __future__ import annotations

import json

import httpx
import pytest

from app.evaluation.base import EvaluationInput, ProviderError
from app.evaluation.gemini import GeminiProvider
from app.evaluation.llm_judge import build_request
from tests.evaluation_fakes import judge_json

KEY = "test-gemini-key-not-real"


def _ok(text: str) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP"}]}


def _provider(handler) -> GeminiProvider:
    return GeminiProvider(
        KEY,
        "gemini-test",
        base_url="https://gemini.invalid/v1beta",
        transport=httpx.MockTransport(handler),
    )


def _request():
    return build_request(EvaluationInput("question", "answer"), 1000)


def test_request_shape_and_auth_header():
    seen: list[httpx.Request] = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, json=_ok(judge_json()))

    text = _provider(handler).generate(_request())
    assert json.loads(text)["clarity"]["score"] == 4
    req = seen[0]
    assert str(req.url) == "https://gemini.invalid/v1beta/models/gemini-test:generateContent"
    assert req.headers["x-goog-api-key"] == KEY
    assert KEY not in str(req.url)  # key never in the URL
    body = json.loads(req.content)
    assert body["systemInstruction"]["parts"][0]["text"].startswith("You are a strict")
    assert body["contents"][0]["role"] == "user"
    assert "answer" in body["contents"][0]["parts"][0]["text"]
    cfg = body["generationConfig"]
    assert cfg["temperature"] == 0
    assert cfg["responseMimeType"] == "application/json"
    props = cfg["responseSchema"]["properties"]
    assert sorted(props) == sorted(
        ["relevance", "clarity", "completeness", "instruction_following"]
    )
    assert "minimum" not in json.dumps(cfg["responseSchema"])  # unsupported keywords stripped


@pytest.mark.parametrize(
    ("status", "retryable"),
    [(429, True), (500, True), (503, True), (408, True), (400, False), (401, False), (403, False)],
)
def test_http_errors_are_classified(status, retryable):
    p = _provider(lambda r: httpx.Response(status, json={"error": {"message": KEY}}))
    with pytest.raises(ProviderError) as exc:
        p.generate(_request())
    assert exc.value.retryable is retryable
    assert KEY not in str(exc.value)


def test_timeout_and_connection_errors_are_retryable():
    def timeout(req):
        raise httpx.ReadTimeout("slow", request=req)

    def refused(req):
        raise httpx.ConnectError("refused", request=req)

    for handler in (timeout, refused):
        with pytest.raises(ProviderError) as exc:
            _provider(handler).generate(_request())
        assert exc.value.retryable


@pytest.mark.parametrize(
    "body",
    [
        {"candidates": []},
        {"promptFeedback": {"blockReason": "SAFETY"}},
        {"candidates": [{"content": {"parts": []}, "finishReason": "MAX_TOKENS"}]},
        ["not", "an", "object"],
    ],
)
def test_empty_or_blocked_answers_are_not_retryable(body):
    with pytest.raises(ProviderError) as exc:
        _provider(lambda r: httpx.Response(200, json=body)).generate(_request())
    assert not exc.value.retryable


def test_non_json_body_is_retryable():
    with pytest.raises(ProviderError) as exc:
        _provider(lambda r: httpx.Response(200, text="<html>")).generate(_request())
    assert exc.value.retryable


def test_multi_part_answer_is_joined():
    body = {"candidates": [{"content": {"parts": [{"text": '{"a":'}, {"text": " 1}"}]}}]}
    assert _provider(lambda r: httpx.Response(200, json=body)).generate(_request()) == '{"a": 1}'


def test_empty_key_rejected():
    with pytest.raises(ValueError):
        GeminiProvider("", "gemini-test")
