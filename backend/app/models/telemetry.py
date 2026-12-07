from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, UUIDPrimaryKeyMixin, enum_column
from app.models.enums import (
    CostStatus,
    EvaluationDimension,
    EvaluationRunStatus,
    EvaluationStatus,
    EventLevel,
    SpanKind,
    SpanStatus,
    TraceStatus,
)

COST = Numeric(18, 8)


class Trace(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "traces"
    __table_args__ = (
        UniqueConstraint("project_id", "external_trace_id", name="uq_traces_project_external"),
        Index("ix_traces_project_started", "project_id", "started_at"),
        Index("ix_traces_project_status_started", "project_id", "status", "started_at"),
        Index("ix_traces_project_duration", "project_id", "duration_ms"),
        Index(
            "ix_traces_attributes_gin", "attributes", postgresql_using="gin"
        ),  # tag filter: attributes @> / ?
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL"), index=True
    )
    external_trace_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    status: Mapped[TraceStatus] = mapped_column(enum_column(TraceStatus, "trace_status"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float | None] = mapped_column(Float)
    # Sums over the spans that reported usage; NULL when none did (unavailable, not 0).
    total_input_tokens: Mapped[int | None] = mapped_column(BigInteger)
    total_output_tokens: Mapped[int | None] = mapped_column(BigInteger)
    # ESTIMATED cost (token usage x configured prices) summed over priced spans; NULL when no
    # span could be priced -- never a guessed zero.
    total_estimated_cost_usd: Mapped[Decimal | None] = mapped_column(COST)
    error_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    user_identifier: Mapped[str | None] = mapped_column(String(200))
    session_identifier: Mapped[str | None] = mapped_column(String(200))
    input: Mapped[str | None] = mapped_column(Text)
    output: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Span(UUIDPrimaryKeyMixin, Base):
    __tablename__ = "spans"
    __table_args__ = (
        UniqueConstraint("project_id", "external_span_id", name="uq_spans_project_external"),
        Index("ix_spans_project_started", "project_id", "started_at"),
        Index("ix_spans_trace", "trace_id"),
        Index("ix_spans_project_kind_started", "project_id", "kind", "started_at"),
        Index("ix_spans_project_model", "project_id", "model"),
        CheckConstraint(
            "(input_tokens IS NULL OR input_tokens >= 0)"
            " AND (output_tokens IS NULL OR output_tokens >= 0)"
            " AND (total_tokens IS NULL OR total_tokens >= 0)"
            " AND (cached_input_tokens IS NULL OR cached_input_tokens >= 0)"
            " AND (reasoning_tokens IS NULL OR reasoning_tokens >= 0)",
            name="tokens_non_negative",
        ),
        CheckConstraint(
            "(estimated_cost_usd IS NULL OR estimated_cost_usd >= 0)"
            " AND (reported_cost_usd IS NULL OR reported_cost_usd >= 0)",
            name="cost_non_negative",
        ),
    )

    trace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("traces.id", ondelete="CASCADE"))
    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    external_span_id: Mapped[str] = mapped_column(String(64))
    parent_span_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("spans.id", ondelete="SET NULL")
    )
    external_parent_span_id: Mapped[str | None] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(200))
    kind: Mapped[SpanKind] = mapped_column(enum_column(SpanKind, "span_kind"))
    status: Mapped[SpanStatus] = mapped_column(enum_column(SpanStatus, "span_status"))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    duration_ms: Mapped[float | None] = mapped_column(Float)
    provider: Mapped[str | None] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(160))
    # Token usage exactly as reported by the provider. NULL = unavailable (NOT zero).
    # input_tokens includes cached_input_tokens; output_tokens includes reasoning_tokens.
    input_tokens: Mapped[int | None] = mapped_column(Integer)
    output_tokens: Mapped[int | None] = mapped_column(Integer)
    total_tokens: Mapped[int | None] = mapped_column(Integer)
    cached_input_tokens: Mapped[int | None] = mapped_column(Integer)
    reasoning_tokens: Mapped[int | None] = mapped_column(Integer)
    usage_source: Mapped[str | None] = mapped_column(String(20))  # openai | gemini | manual
    usage_details: Mapped[dict | None] = mapped_column(JSONB)  # other token categories
    usage_raw: Mapped[dict | None] = mapped_column(JSONB)  # provider usage object as received
    # ACTUAL cost as reported by the provider (if it reports one). Never computed by us.
    reported_cost_usd: Mapped[Decimal | None] = mapped_column(COST)
    # ESTIMATED cost = reported tokens x price table. Kept apart from reported_cost_usd.
    estimated_cost_usd: Mapped[Decimal | None] = mapped_column(COST)
    cost_status: Mapped[CostStatus | None] = mapped_column(enum_column(CostStatus, "cost_status"))
    cost_details: Mapped[dict | None] = mapped_column(JSONB)  # per-component costs and caveats
    pricing_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("model_pricing.id", ondelete="SET NULL")
    )
    pricing_version: Mapped[int | None] = mapped_column(Integer)  # survives pricing row deletion
    input: Mapped[str | None] = mapped_column(Text)
    output: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TelemetryEvent(UUIDPrimaryKeyMixin, Base):
    """A point-in-time event (log line, tool notice, custom marker) within a trace/span."""

    __tablename__ = "telemetry_events"
    __table_args__ = (Index("ix_telemetry_events_project_ts", "project_id", "timestamp"),)

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    trace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("traces.id", ondelete="CASCADE"), index=True
    )
    span_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("spans.id", ondelete="CASCADE"), index=True
    )
    name: Mapped[str] = mapped_column(String(200))
    level: Mapped[EventLevel] = mapped_column(enum_column(EventLevel, "event_level"))
    message: Mapped[str | None] = mapped_column(Text)
    attributes: Mapped[dict] = mapped_column(JSONB, default=dict, server_default="{}")
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Evaluation(UUIDPrimaryKeyMixin, Base):
    """Quality score for one dimension. Only the four allowed dimensions exist."""

    __tablename__ = "evaluations"
    __table_args__ = (
        UniqueConstraint(
            "span_id", "dimension", "evaluator_version", name="uq_evaluations_span_dim_version"
        ),
        CheckConstraint("score IS NULL OR (score >= 0 AND score <= 1)", name="score_range"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    trace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("traces.id", ondelete="CASCADE"), index=True
    )
    span_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("spans.id", ondelete="CASCADE"))
    dimension: Mapped[EvaluationDimension] = mapped_column(
        enum_column(EvaluationDimension, "evaluation_dimension")
    )
    # Normalised to 0..1; NULL until the evaluation completes.
    score: Mapped[float | None] = mapped_column(Float)
    rationale: Mapped[str | None] = mapped_column(Text)
    evaluator: Mapped[str] = mapped_column(String(120))
    evaluator_version: Mapped[str] = mapped_column(String(40))
    status: Mapped[EvaluationStatus] = mapped_column(
        enum_column(EvaluationStatus, "evaluation_status")
    )
    error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class EvaluationRun(UUIDPrimaryKeyMixin, Base):
    """One LLM-judge run for one span: a durable outbox row plus the paid-call ledger.

    * Created in the ingestion transaction (``ON CONFLICT DO NOTHING``), so a re-sent batch never
      creates a second run and nothing is lost when Redis/the worker is down: a periodic sweeper
      re-enqueues pending runs.
    * ``attempts`` is incremented in a committed claim **before** every judge call, so the number
      of paid calls per run can never exceed ``max_attempts``, whatever Celery redelivers.
    * A worker finalises only if the run is still ``running`` with the attempt it claimed
      (fencing), so a stale worker cannot write a duplicate result.
    """

    __tablename__ = "evaluation_runs"
    __table_args__ = (
        UniqueConstraint("span_id", "evaluator_version", name="uq_evaluation_runs_span_version"),
        Index("ix_evaluation_runs_status_updated", "status", "updated_at"),
        CheckConstraint(
            "attempts >= 0 AND max_attempts >= 1 AND attempts <= max_attempts",
            name="attempts_range",
        ),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    trace_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("traces.id", ondelete="CASCADE"))
    span_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("spans.id", ondelete="CASCADE"))
    evaluator: Mapped[str] = mapped_column(String(120))
    evaluator_version: Mapped[str] = mapped_column(String(40))
    status: Mapped[EvaluationRunStatus] = mapped_column(
        enum_column(EvaluationRunStatus, "evaluation_run_status")
    )
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer)
    # running: lease expiry (another worker may reclaim after it); pending: earliest next try.
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(Text)
    trigger: Mapped[str] = mapped_column(String(20))  # auto | manual
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class ErrorRecord(UUIDPrimaryKeyMixin, Base):
    """A recorded error occurrence, for the error log and grouping by fingerprint."""

    __tablename__ = "errors"
    __table_args__ = (
        Index("ix_errors_project_occurred", "project_id", "occurred_at"),
        Index("ix_errors_project_fingerprint", "project_id", "fingerprint", "occurred_at"),
    )

    project_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("projects.id", ondelete="CASCADE"))
    trace_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("traces.id", ondelete="CASCADE"), index=True
    )
    span_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("spans.id", ondelete="CASCADE"), index=True
    )
    error_type: Mapped[str] = mapped_column(String(200))
    message: Mapped[str | None] = mapped_column(Text)
    stack_trace: Mapped[str | None] = mapped_column(Text)
    fingerprint: Mapped[str] = mapped_column(String(64), index=True)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ModelPricing(UUIDPrimaryKeyMixin, Base):
    """USD price per 1M tokens for one provider+model, versioned by effective date.

    ``project_id`` NULL = global default (managed by operators, read-only through the API);
    otherwise a project-specific price owned by that project. Rows are append-only history:
    a price change is a new row (next ``version``) and the previous one gets ``effective_to``.
    No prices are shipped with the application: every price must be entered deliberately.
    """

    __tablename__ = "model_pricing"
    __table_args__ = (
        Index(
            "uq_model_pricing_project_entry",
            "project_id",
            "provider",
            "model",
            "match_prefix",
            "effective_from",
            unique=True,
            postgresql_where=text("project_id IS NOT NULL"),
        ),
        Index(
            "uq_model_pricing_global_entry",
            "provider",
            "model",
            "match_prefix",
            "effective_from",
            unique=True,
            postgresql_where=text("project_id IS NULL"),
        ),
        CheckConstraint(
            "input_price_per_mtok >= 0 AND output_price_per_mtok >= 0"
            " AND (cached_input_price_per_mtok IS NULL OR cached_input_price_per_mtok >= 0)",
            name="price_non_negative",
        ),
        CheckConstraint(
            "effective_to IS NULL OR effective_to > effective_from", name="valid_period"
        ),
        CheckConstraint("version >= 1", name="version_positive"),
    )

    project_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("projects.id", ondelete="CASCADE"), index=True
    )
    provider: Mapped[str] = mapped_column(String(80))  # stored lower-case
    model: Mapped[str] = mapped_column(String(160), index=True)  # stored lower-case
    # If true, ``model`` is a prefix and matches any model name starting with it (opt-in only).
    match_prefix: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    input_price_per_mtok: Mapped[Decimal] = mapped_column(COST)
    output_price_per_mtok: Mapped[Decimal] = mapped_column(COST)
    # Price for cached input tokens; NULL = not configured (cached tokens use the input price).
    cached_input_price_per_mtok: Mapped[Decimal | None] = mapped_column(COST)
    currency: Mapped[str] = mapped_column(String(3), default="USD", server_default="USD")
    version: Mapped[int] = mapped_column(Integer, default=1, server_default="1")
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    source_note: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
