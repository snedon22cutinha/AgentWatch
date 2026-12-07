"""Token-usage extraction from provider responses (OpenAI, Google Gemini).

Rules this module follows:

* Only numbers the provider actually returned are used. A missing or malformed value becomes
  ``None`` ("unavailable"), never ``0`` and never an estimate from the text length.
* Input and output tokens are kept separate. Cached input tokens and other categories
  (reasoning/thinking, audio, prediction, tool-use, per-modality counts) are captured when the
  provider reports them.
* The provider's usage object is kept (JSON-safe) in ``raw`` for auditing.

Normalised meaning of the fields, regardless of provider:

``input_tokens``
    Everything the provider counts as the prompt. *Includes* ``cached_input_tokens``.
``output_tokens``
    Everything billed at the output rate. *Includes* ``reasoning_tokens``.
    OpenAI already includes reasoning tokens in ``completion_tokens``. Gemini reports thinking
    tokens (``thoughtsTokenCount``) separately from ``candidatesTokenCount``, so they are added.
``reasoning_tokens``, ``cached_input_tokens``
    Informational subsets of the two totals above.

Nothing here raises: unrecognised input yields an "unavailable" :class:`Usage`.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Mapping
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from agentwatch import _utils

logger = logging.getLogger("agentwatch")

_MISSING = object()


@dataclass(frozen=True)
class Usage:
    """Normalised token usage. ``None`` means the provider did not report that value."""

    source: str | None = None  # "openai" | "gemini" | "manual" | None
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    cached_input_tokens: int | None = None
    reasoning_tokens: int | None = None
    details: dict[str, int] = field(default_factory=dict)
    raw: dict[str, Any] | None = None
    model: str | None = None  # model name echoed by the provider, if any

    @property
    def available(self) -> bool:
        """True if the provider reported at least one of input/output/total tokens."""
        return any(
            v is not None for v in (self.input_tokens, self.output_tokens, self.total_tokens)
        )


def unavailable(source: str | None = None) -> Usage:
    return Usage(source=source)


# -- generic accessors ---------------------------------------------------------------------


def _get(obj: Any, *names: str) -> Any:
    """First present attribute/key among ``names`` (objects and mappings alike), else None."""
    if obj is None:
        return None
    for name in names:
        value: Any = _MISSING
        try:
            if isinstance(obj, Mapping):
                value = obj.get(name, _MISSING)
            else:
                value = getattr(obj, name, _MISSING)
        except Exception:
            value = _MISSING
        if value is not _MISSING and value is not None:
            return value
    return None


def count(value: Any) -> int | None:
    """A provider token count as a non-negative int, or None if absent/malformed."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if value >= 0 else None
    if isinstance(value, float):
        return int(value) if math.isfinite(value) and value >= 0 and value.is_integer() else None
    if isinstance(value, str) and value.isascii() and value.isdigit():
        return int(value)  # protobuf-JSON encodes some int64 fields as strings
    return None


def _plain(obj: Any, depth: int = 0) -> Any:
    """Mappings, pydantic/dataclass-like objects and attribute bags as plain dicts/lists."""
    if depth > 4:
        return None
    if isinstance(obj, Mapping):
        return {str(k): _plain(v, depth + 1) for k, v in obj.items()}
    if isinstance(obj, list | tuple):
        return [_plain(v, depth + 1) for v in obj]
    if obj is None or isinstance(obj, str | int | float | bool):
        return obj
    for name in ("model_dump", "to_dict"):
        dump = getattr(obj, name, None)
        if callable(dump):
            try:
                return _plain(dump(), depth + 1)
            except Exception:
                return None
    attrs = getattr(obj, "__dict__", None)
    if isinstance(attrs, dict):
        return {k: _plain(v, depth + 1) for k, v in attrs.items() if not k.startswith("_")}
    return getattr(obj, "name", None) if hasattr(obj, "name") else None  # enums


def _raw_dict(obj: Any) -> dict[str, Any] | None:
    """JSON-safe copy of the provider's usage object, for auditing."""
    try:
        data = _plain(obj)
        if not isinstance(data, dict) or not data:
            return None
        out = _utils.to_jsonable(data)
        return out if isinstance(out, dict) else None
    except Exception:
        return None


def _model_name(response: Any, *names: str) -> str | None:
    value = _get(response, *names)
    if isinstance(value, str) and value.strip():
        return value.strip().removeprefix("models/")[:160]
    return None


def _has_any(obj: Any, *names: str) -> bool:
    return _get(obj, *names) is not None


# -- OpenAI ---------------------------------------------------------------------------------

_OPENAI_FIELDS = (
    "prompt_tokens",
    "completion_tokens",
    "input_tokens",
    "output_tokens",
    "total_tokens",
)


def extract_openai_usage(response: Any) -> Usage:
    """Usage from an OpenAI-style response, completion chunk, or bare usage object/dict.

    Handles both Chat Completions (``prompt_tokens`` / ``completion_tokens`` with
    ``*_tokens_details``) and the Responses API (``input_tokens`` / ``output_tokens``).
    """
    try:
        usage = _get(response, "usage")
        if usage is None and _has_any(response, *_OPENAI_FIELDS):
            usage = response  # the usage object itself was passed
        if usage is None:
            return unavailable("openai")

        inp = count(_get(usage, "prompt_tokens", "input_tokens"))
        out = count(_get(usage, "completion_tokens", "output_tokens"))
        total = count(_get(usage, "total_tokens"))

        in_details = _get(usage, "prompt_tokens_details", "input_tokens_details")
        out_details = _get(usage, "completion_tokens_details", "output_tokens_details")
        cached = count(_get(in_details, "cached_tokens"))
        reasoning = count(_get(out_details, "reasoning_tokens"))

        details: dict[str, int] = {}
        for key, container, name in (
            ("input_audio_tokens", in_details, "audio_tokens"),
            ("output_audio_tokens", out_details, "audio_tokens"),
            ("accepted_prediction_tokens", out_details, "accepted_prediction_tokens"),
            ("rejected_prediction_tokens", out_details, "rejected_prediction_tokens"),
        ):
            value = count(_get(container, name))
            if value is not None:
                details[key] = value

        result = Usage(
            source="openai",
            input_tokens=inp,
            output_tokens=out,
            total_tokens=total,
            cached_input_tokens=cached,
            reasoning_tokens=reasoning,
            details=details,
            raw=_raw_dict(usage),
            model=_model_name(response, "model"),
        )
        return result if result.available else Usage(source="openai", model=result.model)
    except Exception:
        logger.debug("agentwatch: OpenAI usage extraction failed", exc_info=True)
        return unavailable("openai")


# -- Gemini ---------------------------------------------------------------------------------

_GEMINI_FIELDS = (
    "prompt_token_count",
    "promptTokenCount",
    "candidates_token_count",
    "candidatesTokenCount",
    "total_token_count",
    "totalTokenCount",
)
_GEMINI_MODALITY_LISTS = (
    ("prompt_tokens_details", "promptTokensDetails", "prompt"),
    ("candidates_tokens_details", "candidatesTokensDetails", "candidates"),
    ("cache_tokens_details", "cacheTokensDetails", "cache"),
    ("tool_use_prompt_tokens_details", "toolUsePromptTokensDetails", "tool_use_prompt"),
)


def _modality_name(modality: Any) -> str | None:
    if modality is None:
        return None
    name = getattr(modality, "name", None)
    text = name if isinstance(name, str) else str(modality)
    text = text.rsplit(".", 1)[-1].strip().lower()
    return text or None


def extract_gemini_usage(response: Any) -> Usage:
    """Usage from a Gemini response (``usage_metadata`` / ``usageMetadata``) or bare metadata.

    Accepts the google-genai SDK objects (snake_case attributes) and REST/JSON dicts
    (camelCase). ``output_tokens`` is ``candidatesTokenCount`` plus ``thoughtsTokenCount`` when
    the latter is reported, because thinking tokens are billed as output.
    """
    try:
        meta = _get(response, "usage_metadata", "usageMetadata")
        if meta is None and _has_any(response, *_GEMINI_FIELDS):
            meta = response  # the metadata object itself was passed
        if meta is None:
            return unavailable("gemini")

        prompt = count(_get(meta, "prompt_token_count", "promptTokenCount"))
        candidates = count(_get(meta, "candidates_token_count", "candidatesTokenCount"))
        total = count(_get(meta, "total_token_count", "totalTokenCount"))
        cached = count(_get(meta, "cached_content_token_count", "cachedContentTokenCount"))
        thoughts = count(_get(meta, "thoughts_token_count", "thoughtsTokenCount"))
        tool_use = count(_get(meta, "tool_use_prompt_token_count", "toolUsePromptTokenCount"))

        output = candidates
        if candidates is not None and thoughts is not None:
            output = candidates + thoughts

        details: dict[str, int] = {}
        if tool_use is not None:
            details["tool_use_prompt_tokens"] = tool_use
        for snake, camel, prefix in _GEMINI_MODALITY_LISTS:
            entries = _get(meta, snake, camel)
            if not isinstance(entries, list | tuple):
                continue
            for entry in entries:
                modality = _modality_name(_get(entry, "modality"))
                tokens = count(_get(entry, "token_count", "tokenCount"))
                if modality and tokens is not None:
                    details[f"{prefix}_{modality}_tokens"] = tokens

        result = Usage(
            source="gemini",
            input_tokens=prompt,
            output_tokens=output,
            total_tokens=total,
            cached_input_tokens=cached,
            reasoning_tokens=thoughts,
            details=details,
            raw=_raw_dict(meta),
            model=_model_name(response, "model_version", "modelVersion"),
        )
        return result if result.available else Usage(source="gemini", model=result.model)
    except Exception:
        logger.debug("agentwatch: Gemini usage extraction failed", exc_info=True)
        return unavailable("gemini")


# -- dispatcher -----------------------------------------------------------------------------

_ALIASES = {
    "openai": "openai",
    "azure_openai": "openai",
    "azure": "openai",
    "gemini": "gemini",
    "google": "gemini",
    "google_genai": "gemini",
    "vertex": "gemini",
}


_OTHER_PROVIDER_MARKERS = (
    "cache_read_input_tokens",
    "cache_creation_input_tokens",
    "server_tool_use",
    "service_tier",
)


def _looks_like_other_provider(response: Any) -> bool:
    """Anthropic-style responses use ``input_tokens``/``output_tokens`` like OpenAI's Responses
    API. Without an explicit provider we only auto-detect shapes we can attribute confidently."""
    usage = _get(response, "usage") or response
    return _has_any(usage, *_OTHER_PROVIDER_MARKERS) or _get(response, "stop_reason") is not None


def extract_usage(response: Any, provider: str | None = None) -> Usage:
    """Extract usage for ``provider`` (``"openai"`` or ``"gemini"``), or auto-detect it.

    Auto-detection looks only at the response's shape. If it can't tell, or the provider is
    unsupported, the result is an unavailable :class:`Usage` -- never a guess.
    """
    try:
        if provider is not None:
            kind = _ALIASES.get(str(provider).strip().lower())
            if kind is None:
                logger.warning(
                    "agentwatch: usage extraction is not supported for provider %r", provider
                )
                return unavailable(None)
        elif _has_any(response, "usage_metadata", "usageMetadata") or _has_any(
            response, *_GEMINI_FIELDS
        ):
            kind = "gemini"
        elif _looks_like_other_provider(response):
            return unavailable(None)  # e.g. Anthropic shares OpenAI's field names: don't mislabel
        elif _has_any(response, "usage") or _has_any(response, *_OPENAI_FIELDS):
            kind = "openai"
        else:
            return unavailable(None)
        return (
            extract_gemini_usage(response) if kind == "gemini" else extract_openai_usage(response)
        )
    except Exception:
        logger.debug("agentwatch: usage extraction failed", exc_info=True)
        return unavailable(None)


def normalize_cost(value: Any) -> str | None:
    """A provider-reported cost in USD as an exact decimal string, or None if unusable."""
    try:
        if value is None or isinstance(value, bool):
            return None
        amount = Decimal(str(value)) if not isinstance(value, Decimal) else value
        if not amount.is_finite() or amount < 0:
            return None
        return format(amount.normalize(), "f")
    except (InvalidOperation, ValueError, TypeError):
        return None
