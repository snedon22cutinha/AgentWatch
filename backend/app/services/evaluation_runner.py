"""Worker-side execution of evaluation runs (synchronous; called from Celery tasks).

Guarantees (all enforced in PostgreSQL, so they hold across redeliveries, retries, duplicate
messages and concurrent workers):

* **Bounded paid calls.** A judge call happens only after a committed claim that increments
  ``attempts`` (``attempts < max_attempts`` in the same UPDATE). Paid calls per run therefore
  never exceed ``max_attempts``; a completed or failed run is never called again.
* **One claimant at a time.** The claim takes a lease (``locked_until``); while it is valid other
  deliveries skip. A crashed worker's run is reclaimable after the lease expires.
* **No duplicate results.** Finalisation is fenced on ``(status=running, attempts=<claimed>)`` and
  rows are inserted with ``ON CONFLICT DO NOTHING`` on (span, dimension, evaluator_version).
* **Disabled means nothing.** With no evaluator configured, runs are left untouched and no
  evaluation rows are written.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Literal

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session, sessionmaker

from app.evaluation.base import (
    DIMENSIONS,
    EvaluationInput,
    EvaluationResult,
    Evaluator,
    InvalidJudgeOutput,
    ProviderError,
)
from app.models import (
    Evaluation,
    EvaluationRun,
    EvaluationRunStatus,
    EvaluationStatus,
    Span,
)

logger = logging.getLogger(__name__)

RETRY_BASE_SECONDS = 30.0
RETRY_MAX_SECONDS = 600.0
MAX_ERROR_CHARS = 500


@dataclass(frozen=True)
class RunOutcome:
    status: Literal["completed", "failed", "retry", "skipped"]
    detail: str
    retry_in: float | None = None  # seconds, for status == "retry"


def retry_delay(attempt: int) -> float:
    return min(RETRY_BASE_SECONDS * 2 ** max(attempt - 1, 0), RETRY_MAX_SECONDS)


def _now_plus(seconds: float) -> object:
    return func.now() + timedelta(seconds=seconds)


@dataclass(frozen=True)
class _Claim:
    attempt: int
    max_attempts: int
    span_id: uuid.UUID
    trace_id: uuid.UUID
    project_id: uuid.UUID
    evaluator_version: str
    input_text: str | None
    output_text: str | None


def _claim(s: Session, run_id: uuid.UUID, lease_seconds: float) -> _Claim | RunOutcome:
    claimable = or_(
        and_(
            EvaluationRun.status == EvaluationRunStatus.PENDING,
            or_(EvaluationRun.locked_until.is_(None), EvaluationRun.locked_until <= func.now()),
        ),
        and_(
            EvaluationRun.status == EvaluationRunStatus.RUNNING,
            EvaluationRun.locked_until <= func.now(),
        ),
    )
    row = s.execute(
        update(EvaluationRun)
        .where(
            EvaluationRun.id == run_id,
            EvaluationRun.attempts < EvaluationRun.max_attempts,
            claimable,
        )
        .values(
            status=EvaluationRunStatus.RUNNING,
            attempts=EvaluationRun.attempts + 1,
            locked_until=_now_plus(lease_seconds),
            updated_at=func.now(),
        )
        .returning(
            EvaluationRun.attempts,
            EvaluationRun.max_attempts,
            EvaluationRun.span_id,
            EvaluationRun.trace_id,
            EvaluationRun.project_id,
            EvaluationRun.evaluator_version,
        )
    ).first()
    if row is not None:
        texts = s.execute(select(Span.input, Span.output).where(Span.id == row.span_id)).first()
        return _Claim(
            attempt=row.attempts,
            max_attempts=row.max_attempts,
            span_id=row.span_id,
            trace_id=row.trace_id,
            project_id=row.project_id,
            evaluator_version=row.evaluator_version,
            input_text=texts.input if texts else None,
            output_text=texts.output if texts else None,
        )

    run = s.get(EvaluationRun, run_id, populate_existing=True)
    if run is None:
        return RunOutcome("skipped", "run not found (span deleted?)")
    if run.status in (EvaluationRunStatus.COMPLETED, EvaluationRunStatus.FAILED):
        return RunOutcome("skipped", f"run already {run.status.value}")
    if run.attempts < run.max_attempts:
        # pending with a backoff not yet elapsed, or running under a live lease elsewhere
        return RunOutcome("skipped", f"run is {run.status.value} and not claimable yet")
    # attempt budget used up and nobody holds a live lease: give up for good
    _mark_failed(s, run, run.last_error or "attempt limit reached")
    return RunOutcome("failed", "attempt limit reached")


def _mark_failed(s: Session, run: EvaluationRun, error: str) -> None:
    run.status = EvaluationRunStatus.FAILED
    run.last_error = error[:MAX_ERROR_CHARS]
    run.locked_until = None
    run.updated_at = func.now()  # type: ignore[assignment]
    s.flush()
    s.execute(
        pg_insert(Evaluation)
        .values(
            [
                {
                    "id": uuid.uuid4(),
                    "project_id": run.project_id,
                    "trace_id": run.trace_id,
                    "span_id": run.span_id,
                    "dimension": d,
                    "score": None,
                    "rationale": None,
                    "evaluator": run.evaluator,
                    "evaluator_version": run.evaluator_version,
                    "status": EvaluationStatus.FAILED,
                    "error": run.last_error,
                }
                for d in DIMENSIONS
            ]
        )
        .on_conflict_do_update(
            constraint="uq_evaluations_span_dim_version",
            set_={"status": EvaluationStatus.FAILED, "error": run.last_error},
            # never overwrite a completed score with a failure
            where=Evaluation.status != EvaluationStatus.COMPLETED,
        )
    )


def _release(
    s: Session, run_id: uuid.UUID, claim: _Claim, error: str, *, retryable: bool
) -> RunOutcome:
    """After a failed attempt: back to pending with a backoff, or failed for good."""
    run = s.scalar(
        select(EvaluationRun)
        .where(
            EvaluationRun.id == run_id,
            EvaluationRun.status == EvaluationRunStatus.RUNNING,
            EvaluationRun.attempts == claim.attempt,
        )
        .with_for_update()
    )
    if run is None:
        return RunOutcome("skipped", "lease lost; another worker owns the run")
    if retryable and claim.attempt < claim.max_attempts:
        delay = retry_delay(claim.attempt)
        run.status = EvaluationRunStatus.PENDING
        run.last_error = error[:MAX_ERROR_CHARS]
        run.locked_until = _now_plus(delay)  # type: ignore[assignment]
        run.updated_at = func.now()  # type: ignore[assignment]
        return RunOutcome("retry", error, retry_in=delay)
    _mark_failed(s, run, error)
    return RunOutcome("failed", error)


def _finalize(
    s: Session, run_id: uuid.UUID, claim: _Claim, evaluator: Evaluator, result: EvaluationResult
) -> RunOutcome:
    done = s.execute(
        update(EvaluationRun)
        .where(
            EvaluationRun.id == run_id,
            EvaluationRun.status == EvaluationRunStatus.RUNNING,
            EvaluationRun.attempts == claim.attempt,  # fencing token
        )
        .values(
            status=EvaluationRunStatus.COMPLETED,
            locked_until=None,
            last_error=None,
            updated_at=func.now(),
            completed_at=func.now(),
        )
        .returning(EvaluationRun.evaluator)
    ).first()
    if done is None:
        return RunOutcome("skipped", "lease lost; result discarded")
    by_dim = {r.dimension: r for r in result.results}
    stmt = pg_insert(Evaluation)
    s.execute(
        stmt.values(
            [
                {
                    "id": uuid.uuid4(),
                    "project_id": claim.project_id,
                    "trace_id": claim.trace_id,
                    "span_id": claim.span_id,
                    "dimension": d,
                    "score": by_dim[d].score,
                    "rationale": by_dim[d].rationale,
                    "evaluator": done.evaluator,
                    "evaluator_version": claim.evaluator_version,
                    "status": EvaluationStatus.COMPLETED,
                    "error": None,
                }
                for d in DIMENSIONS
            ]
        ).on_conflict_do_update(
            constraint="uq_evaluations_span_dim_version",
            # replaces failed placeholders from an earlier (manually retried) run; a completed
            # row is never rewritten
            set_={
                "score": stmt.excluded.score,
                "rationale": stmt.excluded.rationale,
                "status": EvaluationStatus.COMPLETED,
                "error": None,
            },
            where=Evaluation.status != EvaluationStatus.COMPLETED,
        )
    )
    return RunOutcome("completed", "scores stored")


def execute_run(
    session_factory: sessionmaker[Session],
    evaluator: Evaluator | None,
    run_id: uuid.UUID,
    *,
    lease_seconds: float = 120.0,
    on_claimed: Callable[[int], None] | None = None,
) -> RunOutcome:
    """Claim -> one judge call -> finalise. Never raises for expected failures."""
    if evaluator is None:
        return RunOutcome("skipped", "evaluation disabled")

    with session_factory() as s, s.begin():
        claim = _claim(s, run_id, lease_seconds)
    if isinstance(claim, RunOutcome):
        logger.info("evaluation run %s: %s", run_id, claim.detail)
        return claim
    if on_claimed is not None:
        on_claimed(claim.attempt)

    def _give_up(error: str, retryable: bool) -> RunOutcome:
        with session_factory() as s2, s2.begin():
            return _release(s2, run_id, claim, error, retryable=retryable)

    if claim.evaluator_version != evaluator.evaluator_version:
        return _give_up(
            f"evaluator version changed ({claim.evaluator_version} -> "
            f"{evaluator.evaluator_version})",
            False,
        )
    if not (claim.input_text or "").strip() or not (claim.output_text or "").strip():
        return _give_up("span has no input/output to evaluate", False)

    try:
        result = evaluator.evaluate(
            EvaluationInput(input_text=claim.input_text or "", output_text=claim.output_text or "")
        )
        dims = [r.dimension for r in result.results]
        if sorted(dims) != sorted(DIMENSIONS):  # defensive: the parser guarantees this already
            raise InvalidJudgeOutput("result does not cover exactly the allowed dimensions")
    except ProviderError as exc:
        outcome = _give_up(str(exc), exc.retryable)
    except InvalidJudgeOutput as exc:
        # The judge answered badly; asking again is a new (counted) attempt.
        outcome = _give_up(str(exc), True)
    except Exception as exc:  # unexpected bug in a provider: bounded by the attempt cap
        logger.exception("evaluation run %s: unexpected evaluator error", run_id)
        outcome = _give_up(f"unexpected evaluator error: {type(exc).__name__}", True)
    else:
        with session_factory() as s, s.begin():
            outcome = _finalize(s, run_id, claim, evaluator, result)

    logger.info(
        "evaluation run %s attempt %d/%d: %s (%s)",
        run_id,
        claim.attempt,
        claim.max_attempts,
        outcome.status,
        outcome.detail,
    )
    return outcome


def find_dispatchable_runs(
    session_factory: sessionmaker[Session], *, idle_seconds: float = 60.0, limit: int = 500
) -> list[uuid.UUID]:
    """Runs that need a (re-)delivery: pending runs nobody picked up (broker was down, message
    lost) whose backoff has elapsed, and running runs whose lease expired (worker crashed).

    ``updated_at`` is bumped so the same run is not re-sent on every sweep while its message
    waits in the queue. Duplicate messages are harmless: the claim admits one worker.
    """
    with session_factory() as s, s.begin():
        ids = list(
            s.scalars(
                select(EvaluationRun.id)
                .where(
                    or_(
                        and_(
                            EvaluationRun.status == EvaluationRunStatus.PENDING,
                            EvaluationRun.updated_at <= _now_plus(-idle_seconds),
                            or_(
                                EvaluationRun.locked_until.is_(None),
                                EvaluationRun.locked_until <= func.now(),
                            ),
                        ),
                        and_(
                            EvaluationRun.status == EvaluationRunStatus.RUNNING,
                            EvaluationRun.locked_until <= func.now(),
                        ),
                    )
                )
                .order_by(EvaluationRun.updated_at)
                .limit(limit)
                .with_for_update(skip_locked=True)
            )
        )
        if ids:
            s.execute(
                update(EvaluationRun).where(EvaluationRun.id.in_(ids)).values(updated_at=func.now())
            )
    return ids
