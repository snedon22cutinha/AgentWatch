"""Ingestion payloads (contract: ``docs/SDK_WIRE_FORMAT.md``).

Items are validated one at a time by the service so that a single bad span is rejected on its own
without discarding the rest of the batch. All strings are untrusted: NUL characters (which
PostgreSQL cannot store) are stripped, text is truncated and flagged, and ids are restricted to a
safe character set.
"""

from __future__ import annotations

import json
import re
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import (
    AfterValidator,
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

from app.models.enums import SpanKind, SpanStatus

MAX_TEXT_CHARS = 50_000  # per input/output/stack trace; the SDK default is 10 000
MAX_JSON_BYTES = 64 * 1024  # per attributes / usage object
MAX_NAME = 200
MAX_JSON_DEPTH = 32  # nesting inside attributes / usage objects
_ID = re.compile(r"^[A-Za-z0-9_\-.:]{1,64}$")


def _strip_nul(value: Any) -> Any:
    if isinstance(value, str):
        return value.replace("\x00", "")
    if isinstance(value, dict):
        return {_strip_nul(str(k)): _strip_nul(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_strip_nul(v) for v in value]
    return value


def _too_deep(value: Any) -> bool:
    """Iterative, so hostile nesting cannot exhaust the stack of the check itself."""
    stack = [(value, 1)]
    while stack:
        item, depth = stack.pop()
        if isinstance(item, dict | list):
            if depth > MAX_JSON_DEPTH:
                return True
            children = item.values() if isinstance(item, dict) else item
            stack.extend((child, depth + 1) for child in children)
    return False


def _id(value: str) -> str:
    if not _ID.match(value):
        raise ValueError("must be 1-64 characters of letters, digits, '_', '-', '.', ':'")
    return value


def _clean(value: str) -> str:
    return value.replace("\x00", "")


Identifier = Annotated[str, AfterValidator(_id)]
Name = Annotated[str, Field(min_length=1, max_length=MAX_NAME), AfterValidator(_clean)]
OptName = Annotated[str, Field(max_length=MAX_NAME), AfterValidator(_clean)] | None
Tokens = Annotated[int, Field(ge=0, le=2_000_000_000, strict=True)] | None


def _json_dict(value: Any, field: str) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueError(f"{field} must be an object")
    if _too_deep(value):
        raise ValueError(f"{field} is nested more than {MAX_JSON_DEPTH} levels deep")
    value = _strip_nul(value)
    if len(json.dumps(value, default=str)) > MAX_JSON_BYTES:
        raise ValueError(f"{field} is larger than {MAX_JSON_BYTES} bytes")
    return value


class ErrorIn(BaseModel):
    model_config = ConfigDict(extra="ignore")

    type: Annotated[str, Field(min_length=1, max_length=200), AfterValidator(_clean)]
    message: str | None = None
    stack_trace: str | None = None

    @field_validator("message", "stack_trace")
    @classmethod
    def _trim(cls, v: str | None) -> str | None:
        return None if v is None else _clean(v)[:MAX_TEXT_CHARS]


class _Item(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: Name
    started_at: AwareDatetime
    ended_at: AwareDatetime | None = None
    duration_ms: Annotated[float, Field(ge=0, allow_inf_nan=False, le=1e12)] | None = None
    input: str | None = None
    output: str | None = None
    attributes: dict[str, Any] = Field(default_factory=dict)
    error: ErrorIn | None = None

    # set by the validators below when text was shortened
    input_truncated: bool = Field(default=False, exclude=True)
    output_truncated: bool = Field(default=False, exclude=True)

    @field_validator("attributes", mode="before")
    @classmethod
    def _attrs(cls, v: Any) -> Any:
        return {} if v is None else _json_dict(v, "attributes")

    @field_validator("error", mode="before")
    @classmethod
    def _error(cls, v: Any) -> Any:
        return None if not v else v  # an empty error object means "no error"

    @model_validator(mode="after")
    def _times_and_text(self) -> _Item:
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at must not be earlier than started_at")
        for field in ("input", "output"):
            text = getattr(self, field)
            if text is not None:
                text = _clean(text)
                if len(text) > MAX_TEXT_CHARS:
                    text = text[:MAX_TEXT_CHARS]
                    setattr(self, f"{field}_truncated", True)
                setattr(self, field, text)
        return self


class TraceIn(_Item):
    trace_id: Identifier
    agent_name: OptName = None
    status: Literal["success", "error"]
    user_id: OptName = None
    session_id: OptName = None


class SpanIn(_Item):
    span_id: Identifier
    trace_id: Identifier
    parent_span_id: Identifier | None = None
    kind: SpanKind
    status: SpanStatus
    provider: Annotated[str, Field(max_length=80), AfterValidator(_clean)] | None = None
    model: Annotated[str, Field(max_length=160), AfterValidator(_clean)] | None = None
    input_tokens: Tokens = None
    output_tokens: Tokens = None
    total_tokens: Tokens = None
    cached_input_tokens: Tokens = None
    reasoning_tokens: Tokens = None
    usage_source: Literal["openai", "gemini", "manual"] | None = None
    usage_details: dict[str, Any] | None = None
    usage_raw: dict[str, Any] | None = None
    reported_cost_usd: Decimal | None = Field(default=None, ge=0, le=Decimal("1e9"))

    @field_validator("usage_details", "usage_raw", mode="before")
    @classmethod
    def _usage_objects(cls, v: Any) -> Any:
        return _json_dict(v, "usage")

    @field_validator("reported_cost_usd", mode="before")
    @classmethod
    def _cost(cls, v: Any) -> Any:
        if isinstance(v, bool):
            raise ValueError("reported_cost_usd must be a number")
        return v

    @model_validator(mode="after")
    def _not_own_parent(self) -> SpanIn:
        if self.parent_span_id == self.span_id:
            raise ValueError("a span cannot be its own parent")
        return self


class Rejection(BaseModel):
    type: Literal["trace", "span"]
    index: int
    reason: str


class IngestResult(BaseModel):
    accepted_traces: int
    accepted_spans: int
    rejected_count: int
    rejected: list[Rejection]


__all__ = ["IngestResult", "MAX_TEXT_CHARS", "Rejection", "SpanIn", "TraceIn"]
