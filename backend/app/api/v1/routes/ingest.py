from __future__ import annotations

import json
from typing import Annotated, Any

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Request, status

from app.api.deps import AppSettings, DbSession
from app.core import rate_limit
from app.core.errors import AuthenticationError, BadRequestError, PayloadTooLargeError
from app.models import ApiKey
from app.schemas.ingest import IngestResult
from app.services.api_keys import authenticate_api_key
from app.services.evaluation_dispatch import enqueue_runs_async
from app.services.ingest import MAX_ITEMS, ingest_batch

router = APIRouter(prefix="/ingest", tags=["ingest"])

MAX_BODY_BYTES = 5 * 1024 * 1024


async def get_api_key(
    session: DbSession,
    x_agentwatch_key: Annotated[str | None, Header(alias="X-AgentWatch-Key")] = None,
) -> ApiKey:
    if not x_agentwatch_key or len(x_agentwatch_key) > 200:
        raise AuthenticationError("Missing or invalid API key")
    key = await authenticate_api_key(session, x_agentwatch_key.strip())
    if key is None:
        raise AuthenticationError("Missing or invalid API key")  # unknown and revoked look alike
    return key


async def _read_json(request: Request) -> dict[str, Any]:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > MAX_BODY_BYTES:
        raise PayloadTooLargeError(f"Payload exceeds {MAX_BODY_BYTES} bytes")
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():  # stop reading as soon as the limit is crossed
        size += len(chunk)
        if size > MAX_BODY_BYTES:
            raise PayloadTooLargeError(f"Payload exceeds {MAX_BODY_BYTES} bytes")
        chunks.append(chunk)
    try:
        body = json.loads(b"".join(chunks))
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:  # last: absurd nesting
        raise BadRequestError("Body is not valid JSON") from exc
    if not isinstance(body, dict):
        raise BadRequestError("Body must be a JSON object")
    return body


@router.post(
    "/batch",
    response_model=IngestResult,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Ingest a batch of traces and spans from the SDK",
)
async def ingest(
    request: Request,
    session: DbSession,
    settings: AppSettings,
    background: BackgroundTasks,
    key: Annotated[ApiKey, Depends(get_api_key)],
) -> IngestResult:
    await rate_limit.enforce(f"ingest:{key.project_id}", settings.ingest_rate_limit_per_minute)
    body = await _read_json(request)
    traces, spans = body.get("traces", []), body.get("spans", [])
    if not isinstance(traces, list) or not isinstance(spans, list):
        raise BadRequestError("`traces` and `spans` must be arrays")
    if len(traces) + len(spans) > MAX_ITEMS:
        raise PayloadTooLargeError(f"A batch may hold at most {MAX_ITEMS} items")
    result, run_ids = await ingest_batch(session, key.project_id, traces, spans, settings)
    if run_ids:
        # after the response is sent; failures are logged and left to the sweeper
        background.add_task(enqueue_runs_async, run_ids)
    return result
