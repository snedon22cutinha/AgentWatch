"""POST /api/v1/ingest/batch: contract, idempotency, ordering, validation, auth."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import func, select

from app.models import Agent, CostStatus, ErrorRecord, Span, Trace, TraceStatus

P = "/api/v1/projects"
URL = "/api/v1/ingest/batch"
T0 = datetime(2026, 3, 1, 12, 0, 0, tzinfo=UTC)


def iso(dt: datetime) -> str:
    return dt.strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def tid() -> str:
    return uuid.uuid4().hex


def sid() -> str:
    return uuid.uuid4().hex[:16]


def trace(trace_id, **kw):
    base = {
        "trace_id": trace_id,
        "name": "support",
        "agent_name": "support-agent",
        "status": "success",
        "started_at": iso(T0),
        "ended_at": iso(T0 + timedelta(seconds=2)),
        "duration_ms": 2000.0,
        "user_id": "u1",
        "session_id": None,
        "input": "hi",
        "output": "hello",
        "attributes": {"channel": "chat"},
        "error": None,
    }
    base.update(kw)
    return base


def span(trace_id, span_id=None, **kw):
    base = {
        "span_id": span_id or sid(),
        "trace_id": trace_id,
        "parent_span_id": None,
        "name": "tool",
        "kind": "tool",
        "status": "ok",
        "started_at": iso(T0 + timedelta(milliseconds=100)),
        "ended_at": iso(T0 + timedelta(milliseconds=300)),
        "duration_ms": 200.0,
        "provider": None,
        "model": None,
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
        "cached_input_tokens": None,
        "reasoning_tokens": None,
        "usage_source": None,
        "usage_details": None,
        "usage_raw": None,
        "reported_cost_usd": None,
        "input": None,
        "output": None,
        "attributes": {},
        "error": None,
    }
    base.update(kw)
    return base


def llm(trace_id, **kw):
    base = dict(
        kind="llm",
        provider="openai",
        model="m1",
        input_tokens=1000,
        output_tokens=500,
        usage_source="openai",
        name="llm",
    )
    base.update(kw)
    return span(trace_id, **base)


@pytest.fixture
async def setup(client, alice):
    h, _ = alice
    pid = (await client.post(P, json={"name": "p"}, headers=h)).json()["id"]
    key = (await client.post(f"{P}/{pid}/api-keys", json={"name": "k"}, headers=h)).json()
    return {
        "h": h,
        "pid": pid,
        "key": key["key"] if "key" in key else key["raw_key"],
        "key_id": key["id"],
        "kh": {"X-AgentWatch-Key": key.get("key") or key["raw_key"]},
    }


async def send(client, setup, traces=(), spans=(), expect=202, **extra):
    body = {"sdk": {"name": "t", "version": "0"}, "traces": list(traces), "spans": list(spans)}
    r = await client.post(URL, json=body, headers=setup["kh"], **extra)
    assert r.status_code == expect, r.text
    return r.json()


async def count(db, model):
    return await db.scalar(select(func.count()).select_from(model))


# -- happy path ------------------------------------------------------------------------------


async def test_happy_path_stores_everything(client, db, setup):
    t = tid()
    root, child = sid(), sid()
    res = await send(
        client,
        setup,
        [trace(t)],
        [
            span(t, root, name="agent", kind="agent", ended_at=iso(T0 + timedelta(seconds=2))),
            span(t, child, parent_span_id=root, input="q", output="a", attributes={"k": 1}),
        ],
    )
    assert res == {"accepted_traces": 1, "accepted_spans": 2, "rejected_count": 0, "rejected": []}
    tr = (await db.scalars(select(Trace))).one()
    assert (tr.external_trace_id, tr.name, tr.status) == (t, "support", TraceStatus.SUCCESS)
    assert tr.duration_ms == 2000.0  # as measured by the SDK, not summed from spans
    assert tr.user_identifier == "u1" and tr.attributes == {"channel": "chat"}
    agent = (await db.scalars(select(Agent))).one()
    assert agent.name == "support-agent" and tr.agent_id == agent.id
    spans = {s.external_span_id: s for s in await db.scalars(select(Span))}
    assert spans[child].parent_span_id == spans[root].id
    assert spans[root].parent_span_id is None
    assert spans[child].attributes == {"k": 1} and spans[child].input == "q"
    # a tool span is never priced
    assert spans[child].cost_status is None and spans[child].estimated_cost_usd is None
    assert tr.total_input_tokens is None and tr.total_estimated_cost_usd is None


async def test_empty_batch_is_accepted(client, setup):
    res = await send(client, setup)
    assert res["accepted_traces"] == 0 and res["accepted_spans"] == 0


# -- idempotency / ordering --------------------------------------------------------------------


async def test_resending_a_batch_creates_no_duplicates(client, db, setup):
    t = tid()
    items = (
        [trace(t)],
        [llm(t), span(t, error={"type": "X", "message": "m", "stack_trace": "s"}, status="error")],
    )
    for _ in range(3):
        await send(client, setup, *items)
    assert await count(db, Trace) == 1
    assert await count(db, Span) == 2
    assert await count(db, ErrorRecord) == 1
    assert await count(db, Agent) == 1


async def test_span_before_trace_and_child_before_parent(client, db, setup):
    t, root, child = tid(), sid(), sid()
    await send(client, setup, spans=[span(t, child, parent_span_id=root)])
    ph = (await db.scalars(select(Trace))).one()
    assert ph.status == TraceStatus.RUNNING and ph.duration_ms is None  # placeholder
    await send(client, setup, spans=[span(t, root)])
    await send(client, setup, traces=[trace(t)])
    await db.rollback()
    tr = (await db.scalars(select(Trace).execution_options(populate_existing=True))).one()
    assert tr.status == TraceStatus.SUCCESS and tr.name == "support" and tr.duration_ms == 2000.0
    spans = {
        s.external_span_id: s
        for s in await db.scalars(select(Span).execution_options(populate_existing=True))
    }
    assert spans[child].parent_span_id == spans[root].id
    assert await count(db, Trace) == 1


async def test_late_span_does_not_downgrade_a_finished_trace(client, db, setup):
    t = tid()
    await send(client, setup, traces=[trace(t, status="error")])
    await send(client, setup, spans=[span(t)])
    tr = (await db.scalars(select(Trace).execution_options(populate_existing=True))).one()
    assert tr.status == TraceStatus.ERROR and tr.name == "support"


async def test_parent_in_another_trace_is_not_linked(client, db, setup):
    t1, t2, p, c = tid(), tid(), sid(), sid()
    await send(client, setup, spans=[span(t1, p), span(t2, c, parent_span_id=p)])
    child = await db.scalar(select(Span).where(Span.external_span_id == c))
    assert child.parent_span_id is None and child.external_parent_span_id == p


async def test_same_id_twice_in_one_batch_last_wins(client, db, setup):
    t, s = tid(), sid()
    await send(client, setup, spans=[span(t, s, name="first"), span(t, s, name="second")])
    assert (await db.scalars(select(Span))).one().name == "second"


# -- usage and cost -----------------------------------------------------------------------------


async def priced(client, setup):
    r = await client.post(
        f"{P}/{setup['pid']}/pricing",
        headers=setup["h"],
        json={
            "provider": "openai",
            "model": "m1",
            "input_price_per_mtok": "2",
            "output_price_per_mtok": "8",
            "effective_from": "2026-01-01T00:00:00Z",
        },
    )
    assert r.status_code == 201


async def test_llm_span_is_priced_and_trace_totals_are_summed(client, db, setup):
    await priced(client, setup)
    t = tid()
    await send(
        client,
        setup,
        [trace(t)],
        [
            llm(
                t,
                cached_input_tokens=100,
                reasoning_tokens=50,
                total_tokens=1500,
                usage_details={"output_audio_tokens": 3},
                usage_raw={"prompt_tokens": 1000},
                reported_cost_usd="0.0071",
            ),
            llm(t, input_tokens=10, output_tokens=5),
            span(t),
        ],
    )
    first, second = [
        s
        for s in await db.scalars(
            select(Span).where(Span.kind == "llm").order_by(Span.input_tokens.desc())
        )
    ]
    assert first.estimated_cost_usd == D("0.006") and first.cost_status == CostStatus.ESTIMATED
    assert first.pricing_version == 1 and first.cost_details["pricing"]["model"] == "m1"
    assert first.reported_cost_usd == D("0.0071")  # kept apart from the estimate
    assert first.cached_input_tokens == 100 and first.usage_details == {"output_audio_tokens": 3}
    assert first.usage_raw == {"prompt_tokens": 1000}
    assert second.estimated_cost_usd == D("0.00006")
    tr = (await db.scalars(select(Trace))).one()
    assert (tr.total_input_tokens, tr.total_output_tokens) == (1010, 505)
    assert tr.total_estimated_cost_usd == D("0.00606")


async def test_unknown_usage_and_unknown_price_stay_null(client, db, setup):
    t = tid()
    await send(
        client,
        setup,
        [trace(t)],
        [
            llm(t, input_tokens=None, output_tokens=None, usage_source=None),  # no usage
            llm(t, model="mystery"),  # no price
        ],
    )
    by_status = {s.cost_status: s for s in await db.scalars(select(Span))}
    assert set(by_status) == {CostStatus.NO_USAGE, CostStatus.NO_PRICING}
    assert by_status[CostStatus.NO_USAGE].input_tokens is None  # not 0
    for s in by_status.values():
        assert s.estimated_cost_usd is None
    tr = (await db.scalars(select(Trace))).one()
    assert tr.total_estimated_cost_usd is None


async def test_prices_added_later_apply_after_recalculate(client, db, setup):
    t = tid()
    await send(client, setup, [trace(t)], [llm(t)])
    assert (await db.scalars(select(Span))).one().cost_status == CostStatus.NO_PRICING
    await priced(client, setup)
    r = await client.post(f"{P}/{setup['pid']}/pricing/recalculate", headers=setup["h"])
    assert r.json()["estimated"] == 1
    sp = (await db.scalars(select(Span).execution_options(populate_existing=True))).one()
    assert sp.estimated_cost_usd == D("0.006")


# -- errors ---------------------------------------------------------------------------------------


async def test_errors_are_recorded_and_grouped_by_fingerprint(client, db, setup):
    t = tid()

    def err(n):
        return {
            "type": "TimeoutError",
            "message": f"timed out after {n}s",
            "stack_trace": "tb",
        }

    await send(
        client,
        setup,
        [trace(t, status="error", error={"type": "ValueError", "message": "bad"})],
        [
            span(t, status="error", error=err(5)),
            span(t, status="error", error=err(30)),
            span(t, status="error"),
        ],
    )
    rows = list(await db.scalars(select(ErrorRecord)))
    assert len(rows) == 4
    timeouts = [r for r in rows if r.error_type == "TimeoutError"]
    assert len({r.fingerprint for r in timeouts}) == 1  # numbers are normalised
    assert any(r.span_id is None and r.error_type == "ValueError" for r in rows)
    assert any(r.error_type == "Error" and r.message is None for r in rows)  # error span w/o detail
    assert (await db.scalars(select(Trace))).one().error_count == 4


# -- validation and hostile input ---------------------------------------------------------------


@pytest.mark.parametrize(
    "patch,needle",
    [
        ({"kind": "bogus"}, "kind"),
        ({"status": "weird"}, "status"),
        ({"input_tokens": -1}, "input_tokens"),
        ({"input_tokens": 1.5}, "input_tokens"),
        ({"input_tokens": True}, "input_tokens"),
        ({"input_tokens": "12"}, "input_tokens"),
        ({"duration_ms": -1}, "duration_ms"),
        ({"started_at": "2026-03-01T12:00:00"}, "started_at"),  # naive timestamp
        ({"ended_at": "2026-03-01T11:00:00Z"}, "ended_at"),  # before start
        ({"span_id": "has space"}, "span_id"),
        ({"span_id": "x" * 65}, "span_id"),
        ({"name": ""}, "name"),
        ({"name": "n" * 201}, "name"),
        ({"reported_cost_usd": "-1"}, "reported_cost_usd"),
        ({"reported_cost_usd": "NaN"}, "reported_cost_usd"),
        ({"usage_source": "mystery"}, "usage_source"),
        ({"attributes": "not-an-object"}, "attributes"),
        ({"parent_span_id": "SELF"}, "own parent"),
    ],
)
async def test_invalid_span_is_rejected_alone(client, db, setup, patch, needle):
    t = tid()
    bad = span(t, "badspan1")
    patch = {k: ("badspan1" if v == "SELF" else v) for k, v in patch.items()}
    bad.update(patch)
    good = span(t, "goodspan")
    res = await send(client, setup, spans=[good, bad])
    assert res["accepted_spans"] == 1 and res["rejected_count"] == 1
    rej = res["rejected"][0]
    assert rej["type"] == "span" and rej["index"] == 1 and needle in rej["reason"]
    assert [s.external_span_id for s in await db.scalars(select(Span))] == ["goodspan"]


async def test_invalid_trace_rejected_and_non_objects(client, db, setup):
    t = tid()
    res = await send(
        client, setup, [trace(t, status="running"), "nope", trace(tid())], [span(t), 5, None]
    )
    assert res["accepted_traces"] == 1 and res["accepted_spans"] == 1
    assert sorted((r["type"], r["index"]) for r in res["rejected"]) == [
        ("span", 1),
        ("span", 2),
        ("trace", 0),
        ("trace", 1),
    ]


async def test_nul_bytes_and_huge_text_are_handled(client, db, setup):
    t = tid()
    big = "x" * 60_000
    await send(
        client,
        setup,
        [trace(t, input="a\u0000b", attributes={"k\u0000": "v\u0000"})],
        [span(t, input=big, output="ok", attributes={"deep": {"n": ["a\u0000"]}})],
    )
    tr = (await db.scalars(select(Trace))).one()
    assert tr.input == "ab" and tr.attributes == {"k": "v"}
    sp = (await db.scalars(select(Span))).one()
    assert len(sp.input) == 50_000 and sp.attributes["input_truncated"] is True
    assert sp.attributes["deep"] == {"n": ["a"]} and "output_truncated" not in sp.attributes


async def test_huge_attributes_rejected(client, setup):
    t = tid()
    res = await send(client, setup, spans=[span(t, attributes={"k": "x" * 70_000})])
    assert res["rejected_count"] == 1 and "attributes" in res["rejected"][0]["reason"]


async def test_sql_injection_strings_are_just_data(client, db, setup):
    t = tid()
    evil = "'; DROP TABLE spans; --"
    await send(client, setup, [trace(t, name=evil, agent_name=evil[:100])], [span(t, name=evil)])
    assert (await db.scalars(select(Span))).one().name == evil


async def test_long_agent_name_is_truncated(client, db, setup):
    t = tid()
    await send(client, setup, [trace(t, agent_name="a" * 200)])
    assert len((await db.scalars(select(Agent))).one().name) == 120


async def test_rejection_detail_is_capped_but_count_is_exact(client, setup):
    res = await send(client, setup, spans=[{"bad": i} for i in range(150)])
    assert res["rejected_count"] == 150 and len(res["rejected"]) == 100


# -- request level --------------------------------------------------------------------------------


async def test_malformed_bodies(client, setup):
    for content, code in [
        (b"not json", 400),
        (b"[1,2]", 400),
        (b'{"traces": "x"}', 400),
        (b'{"spans": {"a": 1}}', 400),
    ]:
        r = await client.post(
            URL, content=content, headers={**setup["kh"], "content-type": "application/json"}
        )
        assert r.status_code == code, (content, r.text)
        assert r.json()["error"]["code"] == "bad_request"


async def test_size_limits(client, setup):
    too_many = {"spans": [{} for _ in range(1001)]}
    r = await client.post(URL, json=too_many, headers=setup["kh"])
    assert r.status_code == 413
    blob = json.dumps({"traces": [], "spans": [], "pad": "x" * (5 * 1024 * 1024 + 10)})
    r = await client.post(
        URL, content=blob, headers={**setup["kh"], "content-type": "application/json"}
    )
    assert r.status_code == 413


async def test_auth_failures(client, db, setup, alice):
    body = {"traces": [], "spans": []}
    assert (await client.post(URL, json=body)).status_code == 401
    assert (
        await client.post(URL, json=body, headers={"X-AgentWatch-Key": "aw_nope"})
    ).status_code == 401
    assert (
        await client.post(URL, json=body, headers={"X-AgentWatch-Key": "x" * 500})
    ).status_code == 401
    # a dashboard JWT is not an ingestion key
    assert (await client.post(URL, json=body, headers=setup["h"])).status_code == 401
    # revoked key
    r = await client.post(
        f"{P}/{setup['pid']}/api-keys/{setup['key_id']}/revoke", headers=setup["h"]
    )
    assert r.status_code == 200
    r = await client.post(URL, json=body, headers=setup["kh"])
    assert r.status_code == 401
    assert await count(db, Trace) == 0


async def test_key_scopes_data_to_its_own_project(client, db, setup, bob):
    bh, _ = bob
    pid2 = (await client.post(P, json={"name": "other"}, headers=bh)).json()["id"]
    key2 = (await client.post(f"{P}/{pid2}/api-keys", json={"name": "k"}, headers=bh)).json()
    raw2 = key2.get("key") or key2["raw_key"]
    t = tid()  # the same external ids may exist in different projects
    await send(client, setup, [trace(t)], [span(t, "same-span")])
    r = await client.post(
        URL,
        headers={"X-AgentWatch-Key": raw2},
        json={"traces": [trace(t)], "spans": [span(t, "same-span")]},
    )
    assert r.status_code == 202
    assert await count(db, Trace) == 2 and await count(db, Span) == 2
    # and the dashboard of project 1 shows only its own trace
    j = (
        await client.get(
            f"{P}/{setup['pid']}/metrics/slowest",
            params={"from": "2026-01-01T00:00:00Z", "to": "2026-12-31T00:00:00Z"},
            headers=setup["h"],
        )
    ).json()
    assert len(j["items"]) == 1


async def test_last_used_at_is_updated(client, db, setup):
    from app.models import ApiKey

    await send(client, setup)
    key = await db.scalar(select(ApiKey).execution_options(populate_existing=True))
    assert key.last_used_at is not None


async def test_gemini_models_prefix_is_normalised_so_pricing_matches(client, db, setup):
    await client.post(
        f"{P}/{setup['pid']}/pricing",
        headers=setup["h"],
        json={
            "provider": "gemini",
            "model": "gemini-test",
            "input_price_per_mtok": "1",
            "output_price_per_mtok": "2",
            "effective_from": "2020-01-01T00:00:00Z",
        },
    )
    t = tid()
    await send(
        client,
        setup,
        [trace(t)],
        [
            llm(
                t,
                provider="Gemini",
                model="models/gemini-test",
                input_tokens=1_000_000,
                output_tokens=1_000_000,
                usage_source="gemini",
            )
        ],
    )
    sp = (await db.scalars(select(Span))).one()
    assert (sp.provider, sp.model) == ("gemini", "gemini-test")
    assert sp.estimated_cost_usd == D("3")
