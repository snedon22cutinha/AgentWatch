# SDK → backend wire format (v1)

This is the contract between the `agentwatch` SDK (Phase 3) and the ingestion
endpoint (`backend/app/api/v1/routes/ingest.py`, Phase 2). The SDK's unit tests run against a fake
server that follows this document; `backend/tests/integration/test_sdk_end_to_end.py` runs the real SDK
against the real backend.

## Request

```
POST {endpoint}/api/v1/ingest/batch
X-AgentWatch-Key: aw_...            project API key (the project is resolved from it)
Content-Type: application/json
User-Agent: agentwatch-python/<version>
```

```jsonc
{
  "sdk":         {"name": "agentwatch-python", "version": "0.1.0"},
  "project":     "support-bot",      // optional label, informational only; the key decides the project
  "environment": "production",       // optional
  "traces": [ /* Trace objects, see below */ ],
  "spans":  [ /* Span objects, see below */ ]
}
```

A batch holds up to `max_batch_size` (default 100) items in total, in any mix of traces and
spans. Either array may be empty.

### Trace object (sent when the trace finishes)

| Field | Type | Notes |
|-------|------|-------|
| `trace_id` | string (32 hex) | Client-generated. Maps to `traces.external_trace_id`. |
| `name` | string ≤ 200 | |
| `agent_name` | string ≤ 200 | Defaults to `name`. Backend maps/creates the project's agent by this name. |
| `status` | `"success"` \| `"error"` | `error` only if an exception escaped the trace or it was marked failed. |
| `started_at`, `ended_at` | ISO-8601 UTC, `Z` suffix | `ended_at >= started_at` always holds. |
| `duration_ms` | float | Measured with a monotonic clock. |
| `user_id`, `session_id` | string \| null | → `user_identifier`, `session_identifier`. |
| `input`, `output` | string \| null | Truncated to `max_payload_chars` (default 10 000). |
| `attributes` | object | Custom metadata (client defaults merged with per-trace metadata). `input_truncated` / `output_truncated` set to `true` when applicable. |
| `error` | object \| null | `{"type", "message", "stack_trace"}` |

### Span object (sent when the span finishes)

| Field | Type | Notes |
|-------|------|-------|
| `span_id` | string (16 hex) | → `spans.external_span_id`. |
| `trace_id` | string | The owning trace. The trace object may arrive **later** (or in the same batch). |
| `parent_span_id` | string \| null | → `external_parent_span_id`; `null` for a root span. The parent may arrive after the child. |
| `name` | string ≤ 200 | |
| `kind` | `agent` \| `llm` \| `tool` \| `api` \| `chain` \| `other` | |
| `status` | `"ok"` \| `"error"` | |
| `started_at`, `ended_at`, `duration_ms` | as above | |
| `provider`, `model` | string \| null | LLM spans. The backend estimates cost from the versioned price table (unknown model → `NULL`, `cost_status = no_pricing`). |
| `input_tokens`, `output_tokens` | int ≥ 0 \| null | **`null` = the provider did not report it** (never `0`). `input_tokens` includes cached tokens; `output_tokens` includes reasoning/thinking tokens. |
| `total_tokens`, `cached_input_tokens`, `reasoning_tokens` | int ≥ 0 \| null | As reported by the provider; informational subsets/total. |
| `usage_source` | `"openai"` \| `"gemini"` \| `"manual"` \| null | Where the numbers came from. |
| `usage_details` | object \| null | Other categories (audio, prediction, tool-use, per-modality) as `{name: int}`. |
| `usage_raw` | object \| null | The provider's usage object as received, for auditing. |
| `reported_cost_usd` | decimal string \| null | A cost the *provider* reported (actual). Stored separately from the backend's estimate; never mixed. |
| `input`, `output` | string \| null | |
| `attributes` | object | Custom metadata. `auto_closed: true` if the SDK closed a span the user left open. |
| `error` | object \| null | `{"type", "message", "stack_trace"}` → one row in `errors`. |

## Required backend behaviour

- **Idempotent**: the SDK retries whole batches, so delivery is *at-least-once*. Ingestion must
  upsert on `(project_id, external_trace_id)` / `(project_id, external_span_id)` and never
  create duplicates.
- **Order-independent**: spans can arrive before their trace and children before parents;
  resolve `trace_id` / `parent_span_id` references leniently (create the trace row from the
  span's `trace_id` if needed; fill details in when the trace object arrives).
- **Responses**
  - `2xx` (expected `202`): accepted. The body is ignored by the SDK.
  - `401` / `403`: bad or revoked key. The SDK does **not** retry and logs one warning.
  - `429`, `408`, `5xx`: transient. The SDK retries with backoff; a `Retry-After` header (seconds) is honoured (capped at the client's `max_retry_delay`).
  - Any other `4xx` (e.g. `413`, `422`): permanent. The batch is dropped, not retried.
  - Prefer `202` with per-item rejection counts for individually invalid items rather than rejecting a whole batch with `422`, so one bad span cannot discard its neighbours.
- Reject payloads over a sane size limit (suggest 5 MB) with `413`.
- Treat all string fields as untrusted input.

## Backend implementation notes (Phase 2)

- Response: `202 {"accepted_traces", "accepted_spans", "rejected_count", "rejected": [{"type", "index", "reason"}]}`
  (`rejected` lists at most 100 items; the count is exact). Invalid items are rejected individually.
- Limits: body ≤ 5 MiB and ≤ 1000 items per batch → `413`; malformed JSON / non-object body / non-array `traces`/`spans` → `400`.
  Bad, missing or revoked key → `401` (identical responses).
- Ids: 1–64 chars of `[A-Za-z0-9_\-.:]`. Timestamps must carry a timezone. `ended_at >= started_at`.
- Text: NUL characters stripped; `input`/`output` > 50 000 chars are truncated and flagged with
  `attributes.input_truncated` / `output_truncated`; `attributes` / `usage_*` objects > 64 KiB or nested more than 32 levels are rejected.
- A span whose trace has not arrived creates a placeholder trace (`status=running`, `duration_ms=NULL`),
  filled in when the trace arrives. A trace arriving later never overwrites usage/cost of its spans.
- `parent_span_id` links are resolved only within the same trace.
- Trace `agent_name` maps to the project's agent of that name (created on first use, name truncated to 120).
- LLM spans are priced at ingest (`services.cost.price_span`); trace token/cost totals are recomputed from
  spans; `error_count` counts the trace's stored error records. Trace duration is stored as sent.
