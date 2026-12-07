"""Estimated LLM cost: input tokens x input price + output tokens x output price.

* The result is an ESTIMATE from token counts the provider reported and a price table the user
  maintains. It is stored in ``estimated_cost_usd`` and never mixed with ``reported_cost_usd``
  (the provider's own figure, when it supplies one).
* Unknown stays unknown: no usage or no price means NULL plus a ``cost_status`` saying which.
* Each calculation records the price entry and version it used.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CostStatus, ModelPricing, Span, Trace
from app.schemas.pricing import MILLION
from app.services.pricing import resolve_pricing

QUANTUM = Decimal("0.00000001")  # costs are stored with 8 decimal places
ZERO = Decimal(0)


@dataclass(frozen=True)
class CostResult:
    input_cost: Decimal
    cached_input_cost: Decimal
    output_cost: Decimal
    notes: list[str] = field(default_factory=list)

    @property
    def total(self) -> Decimal:
        # components are already rounded, so the stored parts always add up to the total
        return self.input_cost + self.cached_input_cost + self.output_cost


def _money(tokens: int, price_per_mtok: Decimal) -> Decimal:
    return (Decimal(tokens) * price_per_mtok / MILLION).quantize(QUANTUM, rounding=ROUND_HALF_UP)


def compute_cost(
    *,
    input_tokens: int | None,
    output_tokens: int | None,
    cached_input_tokens: int | None,
    input_price_per_mtok: Decimal,
    output_price_per_mtok: Decimal,
    cached_input_price_per_mtok: Decimal | None = None,
) -> CostResult | None:
    """Estimated cost, or None if the token usage is incomplete (never guess a missing side).

    ``input_tokens`` includes ``cached_input_tokens``; ``output_tokens`` includes reasoning.
    Input cost = input tokens x input price per token; output cost likewise. Cached tokens are
    charged at the cached price when one is configured; otherwise at the normal input price
    (flagged in ``notes``, since that can overstate the cost).
    """
    if input_tokens is None or output_tokens is None:
        return None
    notes: list[str] = []
    cached = cached_input_tokens or 0
    if cached > input_tokens:
        notes.append("cached_input_tokens exceeds input_tokens; capped at input_tokens")
        cached = input_tokens
    if cached and cached_input_price_per_mtok is None:
        notes.append(
            "no cached-input price configured: cached tokens charged at the input price "
            "(estimate may be higher than the real cost)"
        )
        billed_cached, billed_plain = 0, input_tokens
    else:
        billed_cached, billed_plain = cached, input_tokens - cached
    return CostResult(
        input_cost=_money(billed_plain, input_price_per_mtok),
        cached_input_cost=_money(billed_cached, cached_input_price_per_mtok or ZERO),
        output_cost=_money(output_tokens, output_price_per_mtok),
        notes=notes,
    )


def _has_llm_signal(span: Span) -> bool:
    return (
        span.kind.value == "llm"
        or span.model is not None
        or any(v is not None for v in (span.input_tokens, span.output_tokens, span.total_tokens))
    )


def _pricing_snapshot(p: ModelPricing) -> dict[str, Any]:
    return {
        "id": str(p.id),
        "version": p.version,
        "scope": "global" if p.project_id is None else "project",
        "provider": p.provider,
        "model": p.model,
        "match_prefix": p.match_prefix,
        "input_price_per_mtok": str(p.input_price_per_mtok),
        "output_price_per_mtok": str(p.output_price_per_mtok),
        "cached_input_price_per_mtok": (
            None if p.cached_input_price_per_mtok is None else str(p.cached_input_price_per_mtok)
        ),
        "currency": p.currency,
    }


def _clear(span: Span, status: CostStatus | None, details: dict[str, Any] | None) -> None:
    span.estimated_cost_usd = None
    span.cost_status = status
    span.cost_details = details
    span.pricing_id = None
    span.pricing_version = None


async def price_span(session: AsyncSession, span: Span) -> CostStatus | None:
    """(Re)compute the estimated cost of one span in place. Does not commit.

    ``reported_cost_usd`` is never touched. Returns the resulting status (None for spans that
    are not LLM calls at all).
    """
    if not _has_llm_signal(span):
        _clear(span, None, None)
        return None
    if span.input_tokens is None or span.output_tokens is None:
        _clear(
            span,
            CostStatus.NO_USAGE,
            {"reason": "provider did not report both input and output tokens"},
        )
        return CostStatus.NO_USAGE
    if not span.provider or not span.model:
        _clear(
            span, CostStatus.NO_PRICING, {"reason": "span has no provider and model to price by"}
        )
        return CostStatus.NO_PRICING

    pricing = await resolve_pricing(
        session, span.project_id, span.provider, span.model, span.started_at
    )
    if pricing is None:
        _clear(
            span,
            CostStatus.NO_PRICING,
            {"reason": f"no price configured for {span.provider}/{span.model} at that time"},
        )
        return CostStatus.NO_PRICING

    result = compute_cost(
        input_tokens=span.input_tokens,
        output_tokens=span.output_tokens,
        cached_input_tokens=span.cached_input_tokens,
        input_price_per_mtok=pricing.input_price_per_mtok,
        output_price_per_mtok=pricing.output_price_per_mtok,
        cached_input_price_per_mtok=pricing.cached_input_price_per_mtok,
    )
    assert result is not None  # both token counts are present
    span.estimated_cost_usd = result.total
    span.cost_status = CostStatus.ESTIMATED
    span.pricing_id = pricing.id
    span.pricing_version = pricing.version
    span.cost_details = {
        "input_cost": str(result.input_cost),
        "cached_input_cost": str(result.cached_input_cost),
        "output_cost": str(result.output_cost),
        "currency": pricing.currency,
        "notes": result.notes,
        "pricing": _pricing_snapshot(pricing),
    }
    return CostStatus.ESTIMATED


async def recompute_trace_totals(session: AsyncSession, trace_ids: Iterable[uuid.UUID]) -> None:
    """Refresh trace-level token/cost sums from their spans (NULL when no span has a value)."""
    ids = list(trace_ids)
    if not ids:
        return
    sums = (
        select(
            Span.trace_id.label("trace_id"),
            func.sum(Span.input_tokens).label("i"),
            func.sum(Span.output_tokens).label("o"),
            func.sum(Span.estimated_cost_usd).label("c"),
        )
        .where(Span.trace_id.in_(ids))
        .group_by(Span.trace_id)
        .subquery()
    )
    await session.execute(
        update(Trace)
        .where(Trace.id == sums.c.trace_id)
        .values(
            total_input_tokens=sums.c.i,
            total_output_tokens=sums.c.o,
            total_estimated_cost_usd=sums.c.c,
        )
    )


async def recalculate_project_costs(
    session: AsyncSession,
    project_id: uuid.UUID,
    *,
    include_priced: bool = False,
    batch_size: int = 500,
) -> dict[str, int]:
    """Re-evaluate spans of a project, e.g. after adding a price for older traffic.

    By default only spans without an estimate are examined. Each span is priced with the entry
    that applied when it started, so re-running is idempotent.
    """
    counts = {"examined": 0, "estimated": 0, "no_usage": 0, "no_pricing": 0, "changed": 0}
    last_id: uuid.UUID | None = None
    while True:
        query = (
            select(Span).where(Span.project_id == project_id).order_by(Span.id).limit(batch_size)
        )
        if last_id is not None:
            query = query.where(Span.id > last_id)
        if not include_priced:
            query = query.where(
                (Span.cost_status.is_(None)) | (Span.cost_status != CostStatus.ESTIMATED)
            )
        spans = list((await session.scalars(query)).all())
        if not spans:
            break
        touched: set[uuid.UUID] = set()
        for span in spans:
            last_id = span.id
            before = (span.estimated_cost_usd, span.cost_status, span.pricing_id)
            status = await price_span(session, span)
            if status is None:
                continue
            counts["examined"] += 1
            counts[status.value] += 1
            if (span.estimated_cost_usd, span.cost_status, span.pricing_id) != before:
                counts["changed"] += 1
                touched.add(span.trace_id)
        await recompute_trace_totals(session, touched)
        await session.commit()
    return counts
