from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel

from app.schemas.query import EvaluationOut


class EvaluationRunOut(BaseModel):
    id: uuid.UUID
    span_id: uuid.UUID
    evaluator: str
    evaluator_version: str
    status: str  # pending | running | completed | failed
    trigger: str  # auto | manual
    attempts: int  # judge calls made so far (never exceeds max_attempts)
    max_attempts: int
    last_error: str | None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None


class EvaluateSpanResponse(BaseModel):
    run: EvaluationRunOut
    enqueued: bool  # a worker message was sent now (a sweeper also retries pending runs)


class SpanEvaluationOut(BaseModel):
    span_id: uuid.UUID
    runs: list[EvaluationRunOut]
    evaluations: list[EvaluationOut]  # one row per allowed dimension per evaluator version
