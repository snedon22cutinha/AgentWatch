"""Telemetry ingestion: validate, upsert traces/spans idempotently, price LLM spans.

Contract: ``docs/SDK_WIRE_FORMAT.md``. Properties this module guarantees:

* **Per-item validation** -- an invalid item is rejected (reported by index); the rest of the
  batch is stored.
* **Idempotent** -- traces/spans are upserted on ``(project_id, external_*_id)``; re-sending a
  batch changes nothing (the SDK delivers at-least-once).
* **Order independent** -- a span may arrive before its trace (a placeholder trace is created
  and filled in when the real one arrives) and before its parent (the parent link is resolved
  once both exist).
* **Honest numbers** -- tokens stay NULL when unreported; costs are estimated by
  ``services.cost.price_span`` (NULL when unknown); trace duration is what the SDK measured, never
  a sum of spans.
* One transaction per batch.
* **Evaluation outbox** -- when quality evaluation is enabled, pending ``evaluation_runs`` rows for
  eligible LLM spans are created in the same transaction (idempotent). Ingestion never talks to
  Redis/Celery itself; the caller enqueues the returned run ids best-effort after commit.
"""

from __future__ import annotations

import hashlib
import re
import uuid
from collections.abc import Sequence
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import Agent, ErrorRecord, Span, Trace, TraceStatus
from app.schemas.ingest import IngestResult, Rejection, SpanIn, TraceIn
from app.services.cost import price_span, recompute_trace_totals
from app.services.evaluation import create_auto_runs

MAX_ITEMS = 1000
AGENT_NAME_MAX = 120


def _reason(exc: ValidationError) -> str:
    first = exc.errors()[0]
    where = ".".join(str(p) for p in first["loc"])
    return f"{where}: {first['msg']}"[:300] if where else first["msg"][:300]


def _validate(
    items: Sequence[Any], model: type[TraceIn] | type[SpanIn], kind: str
) -> tuple[list[Any], list[Rejection]]:
    valid: dict[str, Any] = {}
    rejected: list[Rejection] = []
    id_field = "trace_id" if model is TraceIn else "span_id"
    for index, raw in enumerate(items):
        if not isinstance(raw, dict):
            rejected.append(Rejection(type=kind, index=index, reason="item must be an object"))  # type: ignore[arg-type]
            continue
        try:
            item = model.model_validate(raw)
        except ValidationError as exc:
            rejected.append(Rejection(type=kind, index=index, reason=_reason(exc)))  # type: ignore[arg-type]
            continue
        valid[getattr(item, id_field)] = item  # a repeated id inside one batch: the last wins
    return list(valid.values()), rejected


def _attributes(item: TraceIn | SpanIn) -> dict[str, Any]:
    attrs = dict(item.attributes)
    if item.input_truncated:
        attrs["input_truncated"] = True
    if item.output_truncated:
        attrs["output_truncated"] = True
    return attrs


_DIGITS = re.compile(r"\d+")
_HEX = re.compile(r"0x[0-9a-fA-F]+")


def error_fingerprint(error_type: str, message: str | None) -> str:
    """Group errors by type + first message line with volatile numbers/addresses removed."""
    line = (message or "").strip().splitlines()[0] if (message or "").strip() else ""
    line = _DIGITS.sub("#", _HEX.sub("0x?", line))[:200]
    return hashlib.sha256(f"{error_type}\x1f{line}".encode()).hexdigest()


async def _agent_ids(
    session: AsyncSession, project_id: uuid.UUID, names: set[str]
) -> dict[str, uuid.UUID]:
    if not names:
        return {}
    await session.execute(
        pg_insert(Agent)
        .values([{"project_id": project_id, "name": n, "id": uuid.uuid4()} for n in sorted(names)])
        .on_conflict_do_nothing(constraint="uq_agents_project_id_name")
    )
    rows = await session.execute(
        select(Agent.name, Agent.id).where(Agent.project_id == project_id, Agent.name.in_(names))
    )
    return {name: agent_id for name, agent_id in rows}


async def _upsert_traces(
    session: AsyncSession, project_id: uuid.UUID, traces: list[TraceIn], spans: list[SpanIn]
) -> dict[str, uuid.UUID]:
    agent_names = {t.agent_name[:AGENT_NAME_MAX] for t in traces if t.agent_name}
    agents = await _agent_ids(session, project_id, agent_names)

    given = {t.trace_id for t in traces}
    if traces:
        rows = [
            {
                "id": uuid.uuid4(),
                "project_id": project_id,
                "agent_id": agents.get(t.agent_name[:AGENT_NAME_MAX]) if t.agent_name else None,
                "external_trace_id": t.trace_id,
                "name": t.name,
                "status": TraceStatus(t.status),
                "started_at": t.started_at,
                "ended_at": t.ended_at,
                "duration_ms": t.duration_ms,
                "user_identifier": t.user_id,
                "session_identifier": t.session_id,
                "input": t.input,
                "output": t.output,
                "attributes": _attributes(t),
            }
            for t in traces
        ]
        stmt = pg_insert(Trace)
        stmt = stmt.on_conflict_do_update(
            constraint="uq_traces_project_external",
            set_={
                c: stmt.excluded[c]
                for c in (
                    "agent_id",
                    "name",
                    "status",
                    "started_at",
                    "ended_at",
                    "duration_ms",
                    "user_identifier",
                    "session_identifier",
                    "input",
                    "output",
                    "attributes",
                )
            },
        )
        await session.execute(stmt, rows)

    # spans whose trace has not been seen: create a placeholder so they can be stored now
    first_seen: dict[str, datetime] = {}
    for s in spans:
        if s.trace_id not in given:
            cur = first_seen.get(s.trace_id)
            first_seen[s.trace_id] = s.started_at if cur is None else min(cur, s.started_at)
    if first_seen:
        await session.execute(
            pg_insert(Trace).on_conflict_do_nothing(constraint="uq_traces_project_external"),
            [
                {
                    "id": uuid.uuid4(),
                    "project_id": project_id,
                    "external_trace_id": tid,
                    "name": "(trace not received yet)",
                    "status": TraceStatus.RUNNING,
                    "started_at": started,
                }
                for tid, started in first_seen.items()
            ],
        )

    wanted = given | {s.trace_id for s in spans}
    if not wanted:
        return {}
    rows_ = await session.execute(
        select(Trace.external_trace_id, Trace.id).where(
            Trace.project_id == project_id, Trace.external_trace_id.in_(wanted)
        )
    )
    return {ext: tid for ext, tid in rows_}


async def _upsert_spans(
    session: AsyncSession,
    project_id: uuid.UUID,
    spans: list[SpanIn],
    trace_ids: dict[str, uuid.UUID],
) -> None:
    rows = [
        {
            "id": uuid.uuid4(),
            "trace_id": trace_ids[s.trace_id],
            "project_id": project_id,
            "external_span_id": s.span_id,
            "external_parent_span_id": s.parent_span_id,
            "name": s.name,
            "kind": s.kind,
            "status": s.status,
            "started_at": s.started_at,
            "ended_at": s.ended_at,
            "duration_ms": s.duration_ms,
            "provider": s.provider.strip().lower() if s.provider else None,
            "model": s.model.strip().removeprefix("models/") if s.model else None,
            "input_tokens": s.input_tokens,
            "output_tokens": s.output_tokens,
            "total_tokens": s.total_tokens,
            "cached_input_tokens": s.cached_input_tokens,
            "reasoning_tokens": s.reasoning_tokens,
            "usage_source": s.usage_source,
            "usage_details": s.usage_details,
            "usage_raw": s.usage_raw,
            "reported_cost_usd": s.reported_cost_usd,
            "input": s.input,
            "output": s.output,
            "attributes": _attributes(s),
        }
        for s in spans
    ]
    stmt = pg_insert(Span)
    # trace_id / id / created_at are never changed by a re-send
    update_cols = [
        c for c in rows[0] if c not in ("id", "trace_id", "project_id", "external_span_id")
    ]
    stmt = stmt.on_conflict_do_update(
        constraint="uq_spans_project_external", set_={c: stmt.excluded[c] for c in update_cols}
    )
    await session.execute(stmt, rows)


async def _link_parents(session: AsyncSession, project_id: uuid.UUID, ext_ids: set[str]) -> None:
    """Fill ``parent_span_id`` for spans in this batch and for earlier children of them."""
    parent = Span.__table__.alias("parent")
    child = Span.__table__
    await session.execute(
        update(child)  # type: ignore[arg-type]  # Core UPDATE ... FROM on a Table
        .where(
            child.c.project_id == project_id,
            child.c.external_parent_span_id.is_not(None),
            parent.c.project_id == project_id,
            parent.c.external_span_id == child.c.external_parent_span_id,
            parent.c.trace_id == child.c.trace_id,
            child.c.parent_span_id.is_distinct_from(parent.c.id),
            (child.c.external_span_id.in_(ext_ids)) | (parent.c.external_span_id.in_(ext_ids)),
        )
        .values(parent_span_id=parent.c.id)
    )


async def _replace_errors(
    session: AsyncSession,
    project_id: uuid.UUID,
    traces: list[TraceIn],
    spans: list[SpanIn],
    trace_ids: dict[str, uuid.UUID],
) -> None:
    span_rows = (
        await session.execute(
            select(Span.external_span_id, Span.id).where(
                Span.project_id == project_id,
                Span.external_span_id.in_([s.span_id for s in spans]),
            )
        )
        if spans
        else None
    )
    span_uuid = {ext: sid for ext, sid in span_rows} if span_rows else {}

    batch_trace_ids = [trace_ids[t.trace_id] for t in traces]
    if span_uuid:
        await session.execute(
            delete(ErrorRecord).where(ErrorRecord.span_id.in_(span_uuid.values()))
        )
    if batch_trace_ids:
        await session.execute(
            delete(ErrorRecord).where(
                ErrorRecord.trace_id.in_(batch_trace_ids), ErrorRecord.span_id.is_(None)
            )
        )
    records: list[dict[str, Any]] = []
    for s in spans:
        if s.error is not None or s.status.value == "error":
            err = s.error
            etype = err.type if err else "Error"
            records.append(
                {
                    "id": uuid.uuid4(),
                    "project_id": project_id,
                    "trace_id": trace_ids[s.trace_id],
                    "span_id": span_uuid[s.span_id],
                    "error_type": etype,
                    "message": err.message if err else None,
                    "stack_trace": err.stack_trace if err else None,
                    "fingerprint": error_fingerprint(etype, err.message if err else None),
                    "occurred_at": s.ended_at or s.started_at,
                }
            )
    for t in traces:
        if t.error is not None:
            records.append(
                {
                    "id": uuid.uuid4(),
                    "project_id": project_id,
                    "trace_id": trace_ids[t.trace_id],
                    "span_id": None,
                    "error_type": t.error.type,
                    "message": t.error.message,
                    "stack_trace": t.error.stack_trace,
                    "fingerprint": error_fingerprint(t.error.type, t.error.message),
                    "occurred_at": t.ended_at or t.started_at,
                }
            )
    if records:
        await session.execute(pg_insert(ErrorRecord), records)


async def ingest_batch(
    session: AsyncSession,
    project_id: uuid.UUID,
    traces_raw: Sequence[Any],
    spans_raw: Sequence[Any],
    settings: Settings | None = None,
) -> tuple[IngestResult, list[uuid.UUID]]:
    """Store the batch. Returns the result and the ids of newly created evaluation runs."""
    run_ids: list[uuid.UUID] = []
    traces, rej_t = _validate(traces_raw, TraceIn, "trace")
    spans, rej_s = _validate(spans_raw, SpanIn, "span")
    rejected = rej_t + rej_s

    if traces or spans:
        trace_ids = await _upsert_traces(session, project_id, traces, spans)
        if spans:
            await _upsert_spans(session, project_id, spans, trace_ids)
            await _link_parents(session, project_id, {s.span_id for s in spans})

            # estimate cost for the stored LLM spans (idempotent; NULL when unknown)
            stored = await session.scalars(
                select(Span)
                .where(
                    Span.project_id == project_id,
                    Span.external_span_id.in_([s.span_id for s in spans]),
                )
                .execution_options(populate_existing=True)
            )
            for span in stored:
                await price_span(session, span)
            await session.flush()
            if settings is not None:
                run_ids = await create_auto_runs(
                    session, settings, project_id, [s.span_id for s in spans]
                )

        await _replace_errors(session, project_id, traces, spans, trace_ids)
        touched = set(trace_ids.values())
        await recompute_trace_totals(session, touched)
        await session.execute(
            update(Trace)
            .where(Trace.id.in_(touched))
            .values(
                error_count=select(func.count())
                .select_from(ErrorRecord)
                .where(ErrorRecord.trace_id == Trace.id)
                .scalar_subquery()
            )
        )
    await session.commit()
    result = IngestResult(
        accepted_traces=len(traces),
        accepted_spans=len(spans),
        rejected_count=len(rejected),
        rejected=rejected[:100],  # the count is exact; the detail list is capped
    )
    return result, run_ids
