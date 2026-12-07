"""Google Gemini judge provider (``generateContent`` REST API, via httpx).

* The API key travels in the ``x-goog-api-key`` header (never in the URL, never logged).
* ``trust_env=False``: Celery's prefork workers fork, and proxy lookups after a fork can crash on
  macOS (see CLAUDE.md). The judge therefore does not read proxy environment variables.
* Temperature 0 and JSON-constrained output (``responseMimeType`` + ``responseSchema``).
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

from app.evaluation.base import JudgeRequest, ProviderError

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
_RETRYABLE_STATUS = {408, 429, 500, 502, 503, 504}


def _gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Gemini's responseSchema is an OpenAPI subset: drop keywords it does not accept."""
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key in ("minimum", "maximum"):
            continue
        if key == "properties":
            out[key] = {k: _gemini_schema(v) for k, v in value.items()}
        elif isinstance(value, dict):
            out[key] = _gemini_schema(value)
        else:
            out[key] = value
    return out


class GeminiProvider:
    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout: float = 30.0,
        base_url: str = DEFAULT_BASE_URL,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("Gemini API key is required")
        self.model = model
        self._url = f"{base_url.rstrip('/')}/models/{model}:generateContent"
        self._client = httpx.Client(
            timeout=timeout,
            trust_env=False,
            transport=transport,
            headers={"x-goog-api-key": api_key, "content-type": "application/json"},
        )

    def close(self) -> None:
        self._client.close()

    def generate(self, request: JudgeRequest) -> str:
        body = {
            "systemInstruction": {"parts": [{"text": request.system_instruction}]},
            "contents": [{"role": "user", "parts": [{"text": request.user_content}]}],
            "generationConfig": {
                "temperature": 0,
                "responseMimeType": "application/json",
                "responseSchema": _gemini_schema(request.response_schema),
                "maxOutputTokens": 2048,
            },
        }
        try:
            resp = self._client.post(self._url, json=body)
        except httpx.TimeoutException as exc:
            raise ProviderError("gemini request timed out", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"gemini request failed: {type(exc).__name__}", retryable=True
            ) from exc

        if resp.status_code != 200:
            retryable = resp.status_code in _RETRYABLE_STATUS
            raise ProviderError(f"gemini returned HTTP {resp.status_code}", retryable=retryable)
        try:
            data = resp.json()
        except ValueError as exc:
            raise ProviderError("gemini returned a non-JSON body", retryable=True) from exc
        return _extract_text(data)


def _extract_text(data: Any) -> str:
    if not isinstance(data, dict):
        raise ProviderError("gemini response has an unexpected shape", retryable=False)
    candidates = data.get("candidates") or []
    if not candidates:
        reason = (data.get("promptFeedback") or {}).get("blockReason")
        msg = (
            f"gemini returned no candidates (blockReason={reason})"
            if reason
            else ("gemini returned no candidates")
        )
        raise ProviderError(msg, retryable=False)
    first = candidates[0] if isinstance(candidates[0], dict) else {}
    parts = (first.get("content") or {}).get("parts") or []
    text = "".join(p.get("text", "") for p in parts if isinstance(p, dict))
    if not text:
        finish = first.get("finishReason")
        raise ProviderError(
            f"gemini returned an empty answer (finishReason={finish})", retryable=False
        )
    return text
