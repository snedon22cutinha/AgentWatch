"""Small helpers: ids, timestamps, and safe JSON conversion. Nothing here may raise."""

from __future__ import annotations

import dataclasses
import json
import math
import secrets
import traceback
from collections.abc import Mapping
from datetime import UTC, date, datetime
from enum import Enum
from typing import Any

TRUNCATION_MARKER = "…[truncated]"
MAX_METADATA_KEYS = 50
MAX_ERROR_MESSAGE_CHARS = 2_000
MAX_STACK_CHARS = 8_000
_MAX_DEPTH = 6
_MAX_ITEMS = 100
_MAX_REPR = 300


def new_trace_id() -> str:
    return secrets.token_hex(16)


def new_span_id() -> str:
    return secrets.token_hex(8)


def utcnow() -> datetime:
    return datetime.now(UTC)


def isoformat(dt: datetime) -> str:
    """ISO-8601 in UTC with a trailing Z."""
    return dt.astimezone(UTC).isoformat().replace("+00:00", "Z")


def truncate(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    keep = max(limit - len(TRUNCATION_MARKER), 0)
    return text[:keep] + TRUNCATION_MARKER, True


def _safe_repr(value: object, limit: int = _MAX_REPR) -> str:
    try:
        text = repr(value)
    except Exception:
        text = f"<unrepresentable {type(value).__name__}>"
    return truncate(text, limit)[0]


def to_jsonable(value: Any, *, max_str: int = 10_000, _depth: int = 0) -> Any:
    """Convert an arbitrary Python value into something ``json.dumps`` accepts.

    Never raises; unknown objects fall back to a truncated ``repr``.
    """
    try:
        if value is None or isinstance(value, bool | int):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else str(value)
        if isinstance(value, str):
            return truncate(value, max_str)[0]
        if isinstance(value, Enum):
            return to_jsonable(value.value, max_str=max_str, _depth=_depth + 1)
        if isinstance(value, datetime | date):
            return value.isoformat()
        if isinstance(value, bytes | bytearray | memoryview):
            return f"<{len(value)} bytes>"
        if _depth >= _MAX_DEPTH:
            return _safe_repr(value, 200)
        nxt = _depth + 1
        if isinstance(value, Mapping):
            out: dict[str, Any] = {}
            for i, (k, v) in enumerate(value.items()):
                if i >= _MAX_ITEMS:
                    out["…"] = f"{len(value) - _MAX_ITEMS} more items"
                    break
                out[str(k)] = to_jsonable(v, max_str=max_str, _depth=nxt)
            return out
        if isinstance(value, list | tuple | set | frozenset):
            items = list(value)
            result = [to_jsonable(v, max_str=max_str, _depth=nxt) for v in items[:_MAX_ITEMS]]
            if len(items) > _MAX_ITEMS:
                result.append(f"…{len(items) - _MAX_ITEMS} more items")
            return result
        model_dump = getattr(value, "model_dump", None)  # pydantic v2
        if callable(model_dump) and not isinstance(value, type):
            return to_jsonable(model_dump(), max_str=max_str, _depth=nxt)
        if dataclasses.is_dataclass(value) and not isinstance(value, type):
            fields = {f.name: getattr(value, f.name, None) for f in dataclasses.fields(value)}
            return to_jsonable(fields, max_str=max_str, _depth=nxt)
        if isinstance(value, BaseException):
            return f"{type(value).__name__}: {_safe_repr(str(value), 500)}"
        return _safe_repr(value)
    except Exception:
        return f"<unserializable {type(value).__name__}>"


def to_text(value: Any, limit: int) -> tuple[str, bool]:
    """Render a value as text for the ``input``/``output`` fields. Returns (text, truncated)."""
    try:
        if isinstance(value, str):
            return truncate(value, limit)
        text = json.dumps(to_jsonable(value, max_str=limit), ensure_ascii=False)
        return truncate(text, limit)
    except Exception:
        return truncate(_safe_repr(value, limit), limit)


def clean_metadata_value(value: Any, max_str: int = 1_000) -> Any:
    return to_jsonable(value, max_str=max_str)


def exception_info(exc: BaseException | str, headroom: int = 0) -> dict[str, Any]:
    """Describe an exception for the wire format: type, message and stack trace."""
    if isinstance(exc, str):
        return {
            "type": "Error",
            "message": truncate(exc, MAX_ERROR_MESSAGE_CHARS + headroom)[0],
            "stack_trace": None,
        }
    try:
        cls = type(exc)
        name = cls.__name__ if cls.__module__ == "builtins" else f"{cls.__module__}.{cls.__name__}"
        message = truncate(str(exc), MAX_ERROR_MESSAGE_CHARS + headroom)[0]
        stack: str | None = None
        if exc.__traceback__ is not None:
            stack = truncate(
                "".join(traceback.format_exception(cls, exc, exc.__traceback__)),
                MAX_STACK_CHARS + headroom,
            )[0]
        return {"type": name, "message": message, "stack_trace": stack}
    except Exception:
        return {"type": "Error", "message": "unknown error", "stack_trace": None}
