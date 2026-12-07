"""Read APIs over stored telemetry: trace list/detail, span list, error log.

Everything is a SQL query over ingested rows scoped to a project the caller owns. Lists use keyset
(cursor) pagination ordered by ``(sort column, id)`` with NULLs last, so pages are stable while new
data arrives and cost the same at any depth.
"""

from __future__ import annotations

import base64
import json
import re
import uuid
from collections import defaultdict
from collections.abc import Callable, Sequence
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ColumnElement, Select, and_, distinct, exists, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError, NotFoundError
from app.models import (
    Agent,
    CostStatus,
    ErrorRecord,
    Evaluation,
    Project,
    Span,
    SpanKind,
    SpanStatus,
    Trace,
    TraceStatus,
)
from app.schemas.query import (
    AgentRef,
    CursorPage,
    ErrorGroup,
    ErrorInfo,
    ErrorOccurrence,
    EvaluationOut,
    SpanDetail,
    SpanListItem,
    TraceDetail,
    TraceListItem,
)
from app.services.metrics import _is_llm
from app.services.projects import get_readable_project, readable_by

MAX_DETAIL_SPANS = 5000
MAX_SAMPLE_TRACES = 5
FINGERPRINT = re.compile(r"^[0-9a-f]{64}$")


# -- helpers ---------------------------------------------------------------------------------


def check_range(start: datetime | None, end: datetime | None) -> None:
    for value in (start, end):
        if value is not None and value.tzinfo is None:
            raise BadRequestError(
                "`from` and `to` must include a timezone, e.g. 2026-01-01T00:00:00Z"
            )
    if start is not None and end is not None and start >= end:
        raise BadRequestError("`from` must be earlier than `to`")


def contains(column: Any, text: str) -> ColumnElement[bool]:
    """Case-insensitive substring match with LIKE wildcards in the input escaped."""
    escaped = text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return column.ilike(f"%{escaped}%", escape="\\")


class SortSpec:
    """A sortable column and how to (de)serialise its value inside a cursor."""

    def __init__(self, column: Any, parse: Callable[[str], Any], dump: Callable[[Any], str]):
        self.column, self.parse, self.dump = column, parse, dump
        self.attr: str = column.key  # attribute name on the ORM row (for the next-page cursor)


def _iso(v: datetime) -> str:
    return v.isoformat()


def _s(v: Any) -> str:
    return str(v)


def encode_cursor(sort: str, order: str, value: Any, spec: SortSpec, row_id: uuid.UUID) -> str:
    payload = {
        "s": sort,
        "o": order,
        "v": None if value is None else spec.dump(value),
        "i": str(row_id),
    }
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")


def decode_cursor(raw: str, sort: str, order: str, spec: SortSpec) -> tuple[Any, uuid.UUID]:
    try:
        data = json.loads(base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)))
        if data["s"] != sort or data["o"] != order:
            raise BadRequestError("This cursor belongs to a different sort order")
        value = None if data["v"] is None else spec.parse(data["v"])
        return value, uuid.UUID(data["i"])
    except BadRequestError:
        raise
    except Exception as exc:  # malformed / tampered cursor
        raise BadRequestError("Invalid cursor") from exc


def keyset_page(
    query: Any,
    spec: SortSpec,
    id_col: Any,
    sort: str,
    order: str,
    cursor: str | None,
    limit: int,
) -> Select[Any]:
    """Order by (column dir NULLS LAST, id asc), resume after ``cursor``, fetch limit+1 rows."""
    col = spec.column
    if cursor:
        value, last_id = decode_cursor(cursor, sort, order, spec)
        if value is None:
            query = query.where(and_(col.is_(None), id_col > last_id))
        else:
            beyond = col < value if order == "desc" else col > value
            query = query.where(or_(beyond, and_(col == value, id_col > last_id), col.is_(None)))
    ordered = col.desc().nulls_last() if order == "desc" else col.asc().nulls_last()
    return query.order_by(ordered, id_col.asc()).limit(limit + 1)


def finish_page(
    rows: Sequence[Any],
    limit: int,
    to_item: Callable[[Any], Any],
    cursor_for: Callable[[Any], str],
    total: int | None,
) -> CursorPage[Any]:
    has_more = len(rows) > limit
    page = rows[:limit]
    return CursorPage(
        items=[to_item(r) for r in page],
        next_cursor=cursor_for(page[-1]) if has_more and page else None,
        limit=limit,
        total=total,
    )


# -- coverage (how complete token/cost totals are) -------------------------------------------


async def _trace_stats(
    session: AsyncSession, trace_ids: list[uuid.UUID]
) -> dict[uuid.UUID, dict[str, Any]]:
    if not trace_ids:
        return {}
    rows = await session.execute(
        select(
            Span.trace_id,
            func.count().label("spans"),
            func.count().filter(_is_llm).label("llm"),
            func.count().filter(_is_llm, Span.cost_status == CostStatus.NO_USAGE).label("no_usage"),
            func.count()
            .filter(_is_llm, Span.cost_status == CostStatus.NO_PRICING)
            .label("no_price"),
            func.count().filter(_is_llm, Span.cost_status == CostStatus.ESTIMATED).label("priced"),
            func.array_agg(distinct(Span.model)).filter(Span.model.is_not(None)).label("models"),
        )
        .where(Span.trace_id.in_(trace_ids))
        .group_by(Span.trace_id)
    )
    return {r.trace_id: r._asdict() for r in rows}


def _coverage(stats: dict[str, Any] | None) -> dict[str, Any]:
    if not stats:
        return {
            "llm_spans": 0,
            "llm_spans_without_usage": 0,
            "llm_spans_without_price": 0,
            "cost_complete": False,
        }
    llm = stats["llm"]
    return {
        "llm_spans": llm,
        "llm_spans_without_usage": stats["no_usage"],
        "llm_spans_without_price": stats["no_price"],
        "cost_complete": llm > 0 and stats["priced"] == llm,
    }


# -- traces ----------------------------------------------------------------------------------

TRACE_SORTS: dict[str, SortSpec] = {
    "started_at": SortSpec(Trace.started_at, datetime.fromisoformat, _iso),
    "duration_ms": SortSpec(Trace.duration_ms, float, repr),
    "cost": SortSpec(Trace.total_estimated_cost_usd, Decimal, _s),
    "error_count": SortSpec(Trace.error_count, int, _s),
    "name": SortSpec(Trace.name, str, str),
}


def _trace_item(
    trace: Trace, agent_name: str | None, stats: dict[str, Any] | None
) -> dict[str, Any]:
    return {
        "id": trace.id,
        "external_trace_id": trace.external_trace_id,
        "name": trace.name,
        "agent": AgentRef(id=trace.agent_id, name=agent_name)
        if trace.agent_id and agent_name
        else None,
        "status": trace.status.value,
        "started_at": trace.started_at,
        "ended_at": trace.ended_at,
        "duration_ms": trace.duration_ms,
        "total_input_tokens": trace.total_input_tokens,
        "total_output_tokens": trace.total_output_tokens,
        "total_estimated_cost_usd": trace.total_estimated_cost_usd,
        "error_count": trace.error_count,
        "span_count": stats["spans"] if stats else 0,
        "models": sorted(stats["models"]) if stats and stats["models"] else [],
        "user_identifier": trace.user_identifier,
        "session_identifier": trace.session_identifier,
        "attributes": trace.attributes,
        **_coverage(stats),
    }


async def list_traces(
    session: AsyncSession,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    *,
    start: datetime | None,
    end: datetime | None,
    statuses: list[TraceStatus] | None,
    name: str | None,
    agent_id: uuid.UUID | None,
    model: str | None,
    min_duration_ms: float | None,
    max_duration_ms: float | None,
    has_error: bool | None,
    user_id: str | None,
    session_id: str | None,
    tags: list[str] | None,
    sort: str,
    order: str,
    cursor: str | None,
    limit: int,
    include_total: bool,
) -> CursorPage[TraceListItem]:
    await get_readable_project(session, owner_id, project_id)
    check_range(start, end)
    if sort not in TRACE_SORTS:
        raise BadRequestError(f"sort must be one of: {', '.join(TRACE_SORTS)}")
    if (
        min_duration_ms is not None
        and max_duration_ms is not None
        and min_duration_ms > max_duration_ms
    ):
        raise BadRequestError("min_duration_ms must not exceed max_duration_ms")

    conds: list[Any] = [Trace.project_id == project_id]
    if start:
        conds.append(Trace.started_at >= start)
    if end:
        conds.append(Trace.started_at < end)
    if statuses:
        conds.append(Trace.status.in_(statuses))
    if name:
        conds.append(contains(Trace.name, name))
    if agent_id:
        conds.append(Trace.agent_id == agent_id)
    if model:
        conds.append(
            exists().where(
                Span.trace_id == Trace.id, Span.project_id == project_id, Span.model == model
            )
        )
    if min_duration_ms is not None:
        conds.append(Trace.duration_ms >= min_duration_ms)
    if max_duration_ms is not None:
        conds.append(Trace.duration_ms <= max_duration_ms)
    if has_error is not None:
        conds.append(Trace.error_count > 0 if has_error else Trace.error_count == 0)
    if user_id:
        conds.append(Trace.user_identifier == user_id)
    if session_id:
        conds.append(Trace.session_identifier == session_id)
    for tag in tags or []:
        key, sep, value = tag.partition(":")
        if not key:
            raise BadRequestError("tag must be 'key' or 'key:value'")
        conds.append(
            Trace.attributes.contains({key: value}) if sep else Trace.attributes.has_key(key)
        )

    spec = TRACE_SORTS[sort]
    base = select(Trace, Agent.name).outerjoin(Agent, Agent.id == Trace.agent_id).where(*conds)
    rows = (
        await session.execute(keyset_page(base, spec, Trace.id, sort, order, cursor, limit))
    ).all()
    total = None
    if include_total:
        total = await session.scalar(select(func.count()).select_from(Trace).where(*conds))
    stats = await _trace_stats(session, [t.id for t, _ in rows[:limit]])
    return finish_page(
        rows,
        limit,
        lambda r: TraceListItem(**_trace_item(r[0], r[1], stats.get(r[0].id))),
        lambda r: encode_cursor(sort, order, getattr(r[0], spec.attr), spec, r[0].id),
        total,
    )


def _error_info(rec: ErrorRecord | None) -> ErrorInfo | None:
    if rec is None:
        return None
    return ErrorInfo(
        error_type=rec.error_type,
        message=rec.message,
        stack_trace=rec.stack_trace,
        occurred_at=rec.occurred_at,
    )


def evaluation_out(e: Evaluation) -> EvaluationOut:
    return EvaluationOut(
        id=e.id,
        span_id=e.span_id,
        dimension=e.dimension.value,
        score=e.score,
        rationale=e.rationale,
        evaluator=e.evaluator,
        evaluator_version=e.evaluator_version,
        status=e.status.value,
        error=e.error,
    )


def order_span_tree(spans: list[Span]) -> list[tuple[Span, int]]:
    """Pre-order traversal ``(span, depth)``; siblings by start time.

    Spans whose parent is missing become roots. Spans trapped in a parent cycle (malformed client
    data) are still returned, as roots, so nothing is silently dropped. Iterative: safe for very
    deep traces.
    """
    ordered = sorted(spans, key=lambda s: (s.started_at, str(s.id)))
    by_id = {s.id: s for s in ordered}
    children: dict[uuid.UUID, list[Span]] = defaultdict(list)
    roots: list[Span] = []
    for s in ordered:
        if s.parent_span_id is not None and s.parent_span_id in by_id and s.parent_span_id != s.id:
            children[s.parent_span_id].append(s)
        else:
            roots.append(s)

    result: list[tuple[Span, int]] = []
    seen: set[uuid.UUID] = set()

    def walk(root: Span) -> None:
        stack = [(root, 0)]
        while stack:
            node, depth = stack.pop()
            if node.id in seen:
                continue
            seen.add(node.id)
            result.append((node, depth))
            for child in reversed(children[node.id]):
                stack.append((child, depth + 1))

    for r in roots:
        walk(r)
    for s in ordered:  # cycles: unreachable from any root
        if s.id not in seen:
            walk(s)
    return result


async def get_trace_detail(
    session: AsyncSession, owner_id: uuid.UUID, trace_id: uuid.UUID
) -> TraceDetail:
    row = (
        await session.execute(
            select(Trace, Agent.name)
            .join(Project, Project.id == Trace.project_id)
            .outerjoin(Agent, Agent.id == Trace.agent_id)
            .where(Trace.id == trace_id, readable_by(owner_id))
        )
    ).first()
    if row is None:
        raise NotFoundError("Trace not found")  # other users' traces look identical to missing
    trace, agent_name = row

    span_rows = list(
        await session.scalars(
            select(Span)
            .where(Span.trace_id == trace.id)
            .order_by(Span.started_at, Span.id)
            .limit(MAX_DETAIL_SPANS + 1)
        )
    )
    truncated = len(span_rows) > MAX_DETAIL_SPANS
    span_rows = span_rows[:MAX_DETAIL_SPANS]
    errors = list(
        await session.scalars(select(ErrorRecord).where(ErrorRecord.trace_id == trace.id))
    )
    evals = list(await session.scalars(select(Evaluation).where(Evaluation.trace_id == trace.id)))
    stats = (await _trace_stats(session, [trace.id])).get(trace.id)

    span_error = {e.span_id: e for e in errors if e.span_id is not None}
    trace_error = next((e for e in errors if e.span_id is None), None)
    span_evals: dict[uuid.UUID, list[EvaluationOut]] = defaultdict(list)
    for e in evals:
        if e.span_id is not None:
            span_evals[e.span_id].append(evaluation_out(e))

    spans = [
        SpanDetail(
            id=s.id,
            external_span_id=s.external_span_id,
            parent_span_id=s.parent_span_id,
            external_parent_span_id=s.external_parent_span_id,
            depth=depth,
            offset_ms=(s.started_at - trace.started_at).total_seconds() * 1000,
            name=s.name,
            kind=s.kind.value,
            status=s.status.value,
            started_at=s.started_at,
            ended_at=s.ended_at,
            duration_ms=s.duration_ms,
            provider=s.provider,
            model=s.model,
            input_tokens=s.input_tokens,
            output_tokens=s.output_tokens,
            total_tokens=s.total_tokens,
            cached_input_tokens=s.cached_input_tokens,
            reasoning_tokens=s.reasoning_tokens,
            usage_source=s.usage_source,
            usage_details=s.usage_details,
            reported_cost_usd=s.reported_cost_usd,
            estimated_cost_usd=s.estimated_cost_usd,
            cost_status=s.cost_status.value if s.cost_status else None,
            cost_details=s.cost_details,
            pricing_version=s.pricing_version,
            input=s.input,
            output=s.output,
            attributes=s.attributes,
            error=_error_info(span_error.get(s.id)),
            evaluations=span_evals.get(s.id, []),
        )
        for s, depth in order_span_tree(span_rows)
    ]
    return TraceDetail(
        **_trace_item(trace, agent_name, stats),
        input=trace.input,
        output=trace.output,
        error=_error_info(trace_error),
        spans=spans,
        spans_truncated=truncated,
        evaluations=[evaluation_out(e) for e in evals if e.span_id is None],
    )


# -- spans -----------------------------------------------------------------------------------

SPAN_SORTS: dict[str, SortSpec] = {
    "started_at": SortSpec(Span.started_at, datetime.fromisoformat, _iso),
    "duration_ms": SortSpec(Span.duration_ms, float, repr),
    "cost": SortSpec(Span.estimated_cost_usd, Decimal, _s),
    "name": SortSpec(Span.name, str, str),
}


async def list_spans(
    session: AsyncSession,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    *,
    start: datetime | None,
    end: datetime | None,
    kinds: list[SpanKind] | None,
    statuses: list[SpanStatus] | None,
    name: str | None,
    model: str | None,
    trace_id: uuid.UUID | None,
    min_duration_ms: float | None,
    max_duration_ms: float | None,
    sort: str,
    order: str,
    cursor: str | None,
    limit: int,
    include_total: bool,
) -> CursorPage[SpanListItem]:
    await get_readable_project(session, owner_id, project_id)
    check_range(start, end)
    if sort not in SPAN_SORTS:
        raise BadRequestError(f"sort must be one of: {', '.join(SPAN_SORTS)}")
    if (
        min_duration_ms is not None
        and max_duration_ms is not None
        and min_duration_ms > max_duration_ms
    ):
        raise BadRequestError("min_duration_ms must not exceed max_duration_ms")

    conds: list[Any] = [Span.project_id == project_id]
    if start:
        conds.append(Span.started_at >= start)
    if end:
        conds.append(Span.started_at < end)
    if kinds:
        conds.append(Span.kind.in_(kinds))
    if statuses:
        conds.append(Span.status.in_(statuses))
    if name:
        conds.append(contains(Span.name, name))
    if model:
        conds.append(Span.model == model)
    if trace_id:
        conds.append(Span.trace_id == trace_id)
    if min_duration_ms is not None:
        conds.append(Span.duration_ms >= min_duration_ms)
    if max_duration_ms is not None:
        conds.append(Span.duration_ms <= max_duration_ms)

    spec = SPAN_SORTS[sort]
    base = (
        select(Span, ErrorRecord.error_type)
        .outerjoin(ErrorRecord, ErrorRecord.span_id == Span.id)
        .where(*conds)
    )
    rows = (
        await session.execute(keyset_page(base, spec, Span.id, sort, order, cursor, limit))
    ).all()
    total = None
    if include_total:
        total = await session.scalar(select(func.count()).select_from(Span).where(*conds))

    def item(r: Any) -> SpanListItem:
        s: Span = r[0]
        return SpanListItem(
            id=s.id,
            trace_id=s.trace_id,
            external_span_id=s.external_span_id,
            name=s.name,
            kind=s.kind.value,
            status=s.status.value,
            started_at=s.started_at,
            ended_at=s.ended_at,
            duration_ms=s.duration_ms,
            provider=s.provider,
            model=s.model,
            input_tokens=s.input_tokens,
            output_tokens=s.output_tokens,
            total_tokens=s.total_tokens,
            cached_input_tokens=s.cached_input_tokens,
            reasoning_tokens=s.reasoning_tokens,
            reported_cost_usd=s.reported_cost_usd,
            estimated_cost_usd=s.estimated_cost_usd,
            cost_status=s.cost_status.value if s.cost_status else None,
            error_type=r[1],
        )

    return finish_page(
        rows,
        limit,
        item,
        lambda r: encode_cursor(sort, order, getattr(r[0], spec.attr), spec, r[0].id),
        total,
    )


# -- errors ----------------------------------------------------------------------------------

ERROR_SORTS: dict[str, Any] = {
    "last_seen": func.max(ErrorRecord.occurred_at),
    "first_seen": func.min(ErrorRecord.occurred_at),
    "count": func.count(),
}


async def list_error_groups(
    session: AsyncSession,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    *,
    start: datetime | None,
    end: datetime | None,
    error_type: str | None,
    q: str | None,
    sort: str,
    order: str,
    limit: int,
    offset: int,
) -> tuple[list[ErrorGroup], int]:
    await get_readable_project(session, owner_id, project_id)
    check_range(start, end)
    if sort not in ERROR_SORTS:
        raise BadRequestError(f"sort must be one of: {', '.join(ERROR_SORTS)}")
    conds: list[Any] = [ErrorRecord.project_id == project_id]
    if start:
        conds.append(ErrorRecord.occurred_at >= start)
    if end:
        conds.append(ErrorRecord.occurred_at < end)
    if error_type:
        conds.append(ErrorRecord.error_type == error_type)
    if q:
        conds.append(contains(ErrorRecord.message, q))

    grouped = (
        select(
            ErrorRecord.fingerprint,
            ErrorRecord.error_type,
            func.count().label("n"),
            func.count(distinct(ErrorRecord.trace_id)).label("traces"),
            func.min(ErrorRecord.occurred_at).label("first_seen"),
            func.max(ErrorRecord.occurred_at).label("last_seen"),
        )
        .where(*conds)
        .group_by(ErrorRecord.fingerprint, ErrorRecord.error_type)
    )
    total = await session.scalar(select(func.count()).select_from(grouped.subquery())) or 0
    key = ERROR_SORTS[sort]
    ordered = key.desc() if order == "desc" else key.asc()
    groups = (
        await session.execute(
            grouped.order_by(ordered, ErrorRecord.fingerprint).limit(limit).offset(offset)
        )
    ).all()
    if not groups:
        return [], total

    ranked = (
        select(
            ErrorRecord.fingerprint.label("fingerprint"),
            ErrorRecord.trace_id.label("trace_id"),
            ErrorRecord.message.label("message"),
            func.row_number()
            .over(
                partition_by=ErrorRecord.fingerprint,
                order_by=(ErrorRecord.occurred_at.desc(), ErrorRecord.id),
            )
            .label("rn"),
        )
        .where(*conds, ErrorRecord.fingerprint.in_([g.fingerprint for g in groups]))
        .subquery()
    )
    samples = await session.execute(
        select(ranked.c.fingerprint, ranked.c.trace_id, ranked.c.message, ranked.c.rn)
        .where(ranked.c.rn <= MAX_SAMPLE_TRACES * 4)  # a few extra: de-duplicated below
        .order_by(ranked.c.fingerprint, ranked.c.rn)
    )
    sample_traces: dict[str, list[uuid.UUID]] = defaultdict(list)
    sample_message: dict[str, str | None] = {}
    for fp, trace_id, message, rn in samples:
        if rn == 1:
            sample_message[fp] = message
        if (
            trace_id is not None
            and trace_id not in sample_traces[fp]
            and len(sample_traces[fp]) < MAX_SAMPLE_TRACES
        ):
            sample_traces[fp].append(trace_id)
    return [
        ErrorGroup(
            fingerprint=g.fingerprint,
            error_type=g.error_type,
            sample_message=sample_message.get(g.fingerprint),
            count=g.n,
            affected_traces=g.traces,
            first_seen=g.first_seen,
            last_seen=g.last_seen,
            sample_trace_ids=sample_traces.get(g.fingerprint, []),
        )
        for g in groups
    ], total


async def list_error_occurrences(
    session: AsyncSession,
    owner_id: uuid.UUID,
    project_id: uuid.UUID,
    fingerprint: str,
    limit: int,
    offset: int,
) -> tuple[list[ErrorOccurrence], int]:
    await get_readable_project(session, owner_id, project_id)
    if not FINGERPRINT.match(fingerprint):
        raise NotFoundError("Error group not found")
    cond = and_(ErrorRecord.project_id == project_id, ErrorRecord.fingerprint == fingerprint)
    total = await session.scalar(select(func.count()).select_from(ErrorRecord).where(cond)) or 0
    if total == 0:
        raise NotFoundError("Error group not found")
    rows = await session.execute(
        select(ErrorRecord, Span.name, Span.kind)
        .outerjoin(Span, Span.id == ErrorRecord.span_id)
        .where(cond)
        .order_by(ErrorRecord.occurred_at.desc(), ErrorRecord.id)
        .limit(limit)
        .offset(offset)
    )
    return [
        ErrorOccurrence(
            id=e.id,
            trace_id=e.trace_id,
            span_id=e.span_id,
            span_name=span_name,
            span_kind=span_kind.value if span_kind else None,
            error_type=e.error_type,
            message=e.message,
            stack_trace=e.stack_trace,
            occurred_at=e.occurred_at,
        )
        for e, span_name, span_kind in rows
    ], total
