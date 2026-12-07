"""Optional redaction of sensitive data before anything leaves the process.

The hook is applied to each finished trace/span just before it is queued, so every capture path
goes through it. It fails closed: if the hook raises or returns a non-string, the value is
replaced, never sent unredacted.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from agentwatch import _utils

logger = logging.getLogger("agentwatch")

Redactor = Callable[[str], str]

FAILED = "[redaction failed]"
# With a redactor configured, text is captured this much longer than its limit, so a secret
# that straddles the limit is still seen whole by the hook.
HEADROOM = 2_000
ID_CHARS = 200
METADATA_CHARS = 1_000


def _apply(redact: Redactor, text: str) -> str:
    try:
        result = redact(text)
        if isinstance(result, str):
            return result
        logger.warning("agentwatch: redact returned %s, not str", type(result).__name__)
    except Exception as exc:
        # Log only the exception type: its message may quote the sensitive text.
        logger.warning("agentwatch: redact raised %s", type(exc).__name__)
    return FAILED


def _text(redact: Redactor, text: str, limit: int) -> str:
    """Redact, then enforce the field's real limit."""
    was_cut = len(text) >= limit + HEADROOM and text.endswith(_utils.TRUNCATION_MARKER)
    result = _apply(redact, text)
    if was_cut:
        # The end of a cut value may hold half a secret the hook could not recognise.
        keep = max(min(limit, len(result) - HEADROOM), 0)
        return result[:keep] + _utils.TRUNCATION_MARKER
    return _utils.truncate(result, limit)[0]


def _tree(redact: Redactor, value: Any, limit: int) -> Any:
    if isinstance(value, str):
        return _text(redact, value, limit)
    if isinstance(value, dict):
        return {_text(redact, str(k), limit): _tree(redact, v, limit) for k, v in value.items()}
    if isinstance(value, list):
        return [_tree(redact, v, limit) for v in value]
    return value  # numbers, booleans, None


def redact_item(item: dict[str, Any], redact: Redactor, max_payload_chars: int) -> dict[str, Any]:
    """Redact a wire-format trace or span. Names, models and ids set by code are left alone."""
    out = dict(item)
    for field in ("input", "output"):
        if out.get(field) is not None:
            out[field] = _text(redact, out[field], max_payload_chars)
    for field in ("user_id", "session_id"):
        if out.get(field) is not None:
            out[field] = _text(redact, out[field], ID_CHARS)
    for field in ("attributes", "usage_details", "usage_raw"):
        if out.get(field) is not None:
            out[field] = _tree(redact, out[field], METADATA_CHARS)
    error = out.get("error")
    if error is not None:
        out["error"] = {
            **error,
            "message": None
            if error.get("message") is None
            else _text(redact, error["message"], _utils.MAX_ERROR_MESSAGE_CHARS),
            "stack_trace": None
            if error.get("stack_trace") is None
            else _text(redact, error["stack_trace"], _utils.MAX_STACK_CHARS),
        }
    return out
