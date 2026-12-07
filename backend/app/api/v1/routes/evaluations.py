from __future__ import annotations

import uuid

from fastapi import APIRouter, BackgroundTasks, status

from app.api.deps import AppSettings, CurrentUser, DbSession
from app.schemas.evaluation import EvaluateSpanResponse, SpanEvaluationOut
from app.services import evaluation as evaluation_service
from app.services.evaluation_dispatch import enqueue_runs_async

router = APIRouter(tags=["evaluations"])


@router.post(
    "/spans/{span_id}/evaluate",
    response_model=EvaluateSpanResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Queue a quality evaluation of an LLM span (409 when evaluation is disabled)",
)
async def evaluate_span(
    span_id: uuid.UUID,
    user: CurrentUser,
    session: DbSession,
    settings: AppSettings,
    background: BackgroundTasks,
) -> EvaluateSpanResponse:
    run, should_enqueue = await evaluation_service.request_span_evaluation(
        session, settings, user.id, span_id
    )
    if should_enqueue:
        background.add_task(enqueue_runs_async, [run.id])
    return EvaluateSpanResponse(run=run, enqueued=should_enqueue)


@router.get(
    "/spans/{span_id}/evaluations",
    response_model=SpanEvaluationOut,
    summary="Evaluation runs and per-dimension scores for a span",
)
async def get_span_evaluations(
    span_id: uuid.UUID, user: CurrentUser, session: DbSession
) -> SpanEvaluationOut:
    return await evaluation_service.get_span_evaluation(session, user.id, span_id)
