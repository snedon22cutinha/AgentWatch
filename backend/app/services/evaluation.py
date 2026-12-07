"""Evaluation runs on the API side: creation at ingest, manual trigger, read-back.

Nothing here calls an LLM. Runs are durable rows (``evaluation_runs``); the worker
(``services.evaluation_runner``) claims and executes them. When evaluation is disabled no run is
created, so no scores can ever appear.
"""

from __future__ import annotations

import hashlib
import uuid
from collections.abc import Sequence
from typing import Any

from sqlalchemy import and_, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import BadRequestError, EvaluationDisabledError, NotFoundError
from app.evaluation.factory import evaluator_identity
from app.models import (
    Evaluation,
    EvaluationRun,
    EvaluationRunStatus,
    Project,
    Span,
    SpanKind,
    SpanStatus,
)
from app.schemas.evaluation import EvaluationRunOut, SpanEvaluationOut
from app.services.projects import get_owned_project, readable_by
from app.services.query import evaluation_out


def eligibility_conditions() -> list[Any]:
    """An LLM span that finished OK with both an input and an output to judge."""
    return [
        Span.kind == SpanKind.LLM,
        Span.status == SpanStatus.OK,
        Span.input.is_not(None),
        func.length(func.btrim(Span.input)) > 0,
        Span.output.is_not(None),
        func.length(func.btrim(Span.output)) > 0,
    ]


def is_sampled(span_id: uuid.UUID, rate: float) -> bool:
    """Deterministic per span: re-sending a batch never flips the decision."""
    if rate >= 1.0:
        return True
    if rate <= 0.0:
        return False
    bucket = int.from_bytes(hashlib.sha256(span_id.bytes).digest()[:8], "big") / 2**64
    return bucket < rate


async def create_auto_runs(
    session: AsyncSession,
    settings: Settings,
    project_id: uuid.UUID,
    external_span_ids: Sequence[str],
) -> list[uuid.UUID]:
    """Create pending runs for eligible, sampled spans of this batch (inside its transaction).

    Idempotent: ``ON CONFLICT DO NOTHING`` on (span, evaluator_version) means a re-sent batch
    returns no new run ids (and therefore enqueues nothing). Returns only newly created runs.
    """
    if not settings.evaluation_enabled or not external_span_ids:
        return []
    candidates = await session.execute(
        select(Span.id, Span.trace_id).where(
            Span.project_id == project_id,
            Span.external_span_id.in_(list(external_span_ids)),
            *eligibility_conditions(),
        )
    )
    evaluator, version = evaluator_identity(settings)
    rows = [
        {
            "id": uuid.uuid4(),
            "project_id": project_id,
            "trace_id": trace_id,
            "span_id": span_id,
            "evaluator": evaluator,
            "evaluator_version": version,
            "status": EvaluationRunStatus.PENDING,
            "attempts": 0,
            "max_attempts": settings.evaluation_max_attempts,
            "trigger": "auto",
        }
        for span_id, trace_id in candidates
        if is_sampled(span_id, settings.evaluation_sample_rate)
    ]
    if not rows:
        return []
    created = await session.scalars(
        pg_insert(EvaluationRun)
        .values(rows)
        .on_conflict_do_nothing(constraint="uq_evaluation_runs_span_version")
        .returning(EvaluationRun.id)
    )
    return list(created)


async def _readable_span(session: AsyncSession, user_id: uuid.UUID, span_id: uuid.UUID) -> Span:
    span = await session.scalar(
        select(Span)
        .join(Project, Project.id == Span.project_id)
        .where(Span.id == span_id, readable_by(user_id))
    )
    if span is None:
        raise NotFoundError("Span not found")  # other users' spans look identical to missing
    return span


def _run_out(run: EvaluationRun) -> EvaluationRunOut:
    return EvaluationRunOut(
        id=run.id,
        span_id=run.span_id,
        evaluator=run.evaluator,
        evaluator_version=run.evaluator_version,
        status=run.status.value,
        trigger=run.trigger,
        attempts=run.attempts,
        max_attempts=run.max_attempts,
        last_error=run.last_error,
        created_at=run.created_at,
        updated_at=run.updated_at,
        completed_at=run.completed_at,
    )


async def request_span_evaluation(
    session: AsyncSession, settings: Settings, owner_id: uuid.UUID, span_id: uuid.UUID
) -> tuple[EvaluationRunOut, bool]:
    """Manual trigger. Returns (run, should_enqueue).

    * Disabled -> ``EvaluationDisabledError``; nothing is written.
    * A completed / pending / running run is returned unchanged (no new judge call).
    * A failed run is reset to pending with a fresh attempt budget: an explicit user request to
      try again (the only way a span is ever judged again under the same evaluator version).
    """
    span = await _readable_span(session, owner_id, span_id)
    # Evaluating costs money, so it is a change: owner only.
    await get_owned_project(session, owner_id, span.project_id)
    if not settings.evaluation_enabled:
        raise EvaluationDisabledError(
            "Quality evaluation is disabled on this server (set EVALUATION_ENABLED=true)"
        )
    eligible = await session.scalar(
        select(func.count()).select_from(Span).where(Span.id == span.id, *eligibility_conditions())
    )
    if not eligible:
        raise BadRequestError(
            "Only finished LLM spans (kind=llm, status=ok) with an input and output can be "
            "evaluated"
        )
    evaluator, version = evaluator_identity(settings)
    await session.execute(
        pg_insert(EvaluationRun)
        .values(
            id=uuid.uuid4(),
            project_id=span.project_id,
            trace_id=span.trace_id,
            span_id=span.id,
            evaluator=evaluator,
            evaluator_version=version,
            status=EvaluationRunStatus.PENDING,
            attempts=0,
            max_attempts=settings.evaluation_max_attempts,
            trigger="manual",
        )
        .on_conflict_do_nothing(constraint="uq_evaluation_runs_span_version")
    )
    # Reset a failed run (conditional, so concurrent requests reset it once).
    await session.execute(
        update(EvaluationRun)
        .where(
            and_(
                EvaluationRun.span_id == span.id,
                EvaluationRun.evaluator_version == version,
                EvaluationRun.status == EvaluationRunStatus.FAILED,
            )
        )
        .values(
            status=EvaluationRunStatus.PENDING,
            attempts=0,
            max_attempts=settings.evaluation_max_attempts,
            locked_until=None,
            trigger="manual",
            updated_at=func.now(),
            completed_at=None,
        )
    )
    await session.commit()
    run = await session.scalar(
        select(EvaluationRun)
        .where(EvaluationRun.span_id == span.id, EvaluationRun.evaluator_version == version)
        .execution_options(populate_existing=True)
    )
    assert run is not None
    return _run_out(run), run.status == EvaluationRunStatus.PENDING


async def get_span_evaluation(
    session: AsyncSession, owner_id: uuid.UUID, span_id: uuid.UUID
) -> SpanEvaluationOut:
    span = await _readable_span(session, owner_id, span_id)
    runs = await session.scalars(
        select(EvaluationRun)
        .where(EvaluationRun.span_id == span.id)
        .order_by(EvaluationRun.created_at.desc())
    )
    evals = await session.scalars(
        select(Evaluation)
        .where(Evaluation.span_id == span.id)
        .order_by(Evaluation.evaluator_version, Evaluation.dimension)
    )
    return SpanEvaluationOut(
        span_id=span.id,
        runs=[_run_out(r) for r in runs],
        evaluations=[evaluation_out(e) for e in evals],
    )
