"""Dashboard metrics. Rows are seeded directly as TEST data (no ingest endpoint exists yet) and
every expected number is computed by hand."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest

from app.models import Agent, CostStatus, Span, SpanKind, SpanStatus, Trace, TraceStatus

P = "/api/v1/projects"
NOW = datetime.now(UTC).replace(microsecond=0)
FROM = (NOW - timedelta(days=2)).isoformat()
TO = (NOW + timedelta(hours=1)).isoformat()
Q = {"from": FROM, "to": TO}


async def make_project(client, h, name="p"):
    return (await client.post(P, json={"name": name}, headers=h)).json()["id"]


async def add_trace(db, pid, *, duration, agent=None, name="t", age_h=1.0):
    t = Trace(
        project_id=uuid.UUID(pid),
        agent_id=agent,
        external_trace_id=uuid.uuid4().hex,
        name=name,
        status=TraceStatus.SUCCESS,
        started_at=NOW - timedelta(hours=age_h),
        duration_ms=duration,
    )
    db.add(t)
    await db.flush()
    return t


def add_span(
    db,
    t,
    *,
    kind=SpanKind.LLM,
    model="m1",
    provider="openai",
    inp=None,
    out=None,
    total=None,
    cached=None,
    reasoning=None,
    est=None,
    reported=None,
    status=None,
    duration=1.0,
):
    db.add(
        Span(
            trace_id=t.id,
            project_id=t.project_id,
            external_span_id=uuid.uuid4().hex,
            name="s",
            kind=kind,
            status=SpanStatus.OK,
            started_at=t.started_at,
            duration_ms=duration,
            provider=provider if kind == SpanKind.LLM else None,
            model=model if kind == SpanKind.LLM else None,
            input_tokens=inp,
            output_tokens=out,
            total_tokens=total,
            cached_input_tokens=cached,
            reasoning_tokens=reasoning,
            estimated_cost_usd=est,
            reported_cost_usd=reported,
            cost_status=status,
        )
    )


@pytest.fixture
async def seeded(client, db, alice):
    h, _ = alice
    pid = await make_project(client, h)
    a1 = Agent(project_id=uuid.UUID(pid), name="support")
    a2 = Agent(project_id=uuid.UUID(pid), name="sales")
    db.add_all([a1, a2])
    await db.flush()
    t1 = await add_trace(db, pid, duration=100.0, agent=a1.id, name="fast")
    t2 = await add_trace(db, pid, duration=300.0, agent=a1.id, name="slow")
    t3 = await add_trace(db, pid, duration=200.0, agent=a2.id, name="mid")
    t4 = await add_trace(db, pid, duration=900.0, agent=None, name="old", age_h=24 * 20)  # outside
    # t1: priced openai call + tool
    add_span(db, t1, inp=1000, out=500, cached=200, est=D("0.006"), status=CostStatus.ESTIMATED)
    add_span(db, t1, kind=SpanKind.TOOL, duration=40.0)
    # t2: gemini with reasoning, reported cost, priced
    add_span(
        db,
        t2,
        model="g1",
        provider="gemini",
        inp=2000,
        out=300,
        total=2500,
        reasoning=200,
        est=D("0.010"),
        reported=D("0.0125"),
        status=CostStatus.ESTIMATED,
    )
    # t3: unpriced model, and a call with no usage at all
    add_span(db, t3, model="mystery", inp=50, out=50, status=CostStatus.NO_PRICING)
    add_span(db, t3, model="m1", status=CostStatus.NO_USAGE)
    add_span(db, t4, inp=999999, out=999999, est=D("99"), status=CostStatus.ESTIMATED)
    await db.commit()
    return h, pid


async def get(client, h, pid, path, **extra):
    r = await client.get(f"{P}/{pid}/metrics/{path}", params={**Q, **extra}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def test_summary_exact_numbers(client, seeded):
    h, pid = seeded
    j = await get(client, h, pid, "summary")
    assert j["llm_spans"] == 4
    assert j["spans_with_usage"] == 3 and j["spans_without_usage"] == 1
    tk = j["tokens"]
    assert tk["input_tokens"] == 1000 + 2000 + 50
    assert tk["output_tokens"] == 500 + 300 + 50
    assert tk["total_tokens"] == 1500 + 2500 + 100  # provider total preferred, else in+out
    assert tk["cached_input_tokens"] == 200 and tk["reasoning_tokens"] == 200
    c = j["cost"]
    assert D(c["estimated_cost_usd"]) == D("0.016")
    assert D(c["reported_cost_usd"]) == D("0.0125")  # separate from the estimate
    assert (c["estimated_spans"], c["no_pricing_spans"], c["no_usage_spans"]) == (2, 1, 1)
    assert c["reported_cost_spans"] == 1
    lat = j["trace_latency"]
    assert lat["count"] == 3 and lat["avg_ms"] == pytest.approx(200.0)
    assert lat["p50_ms"] == pytest.approx(200.0) and lat["max_ms"] == 300.0


async def test_empty_project_reports_null_not_zero(client, alice):
    h, _ = alice
    pid = await make_project(client, h)
    j = await get(client, h, pid, "summary")
    assert j["tokens"]["total_tokens"] is None and j["tokens"]["input_tokens"] is None
    assert j["cost"]["estimated_cost_usd"] is None and j["cost"]["reported_cost_usd"] is None
    assert j["trace_latency"]["avg_ms"] is None and j["trace_latency"]["count"] == 0
    assert (await get(client, h, pid, "slowest"))["items"] == []
    assert (await get(client, h, pid, "cost/by-model"))["items"] == []


async def test_latency_by_kind_uses_trace_duration_not_span_sum(client, db, alice):
    h, _ = alice
    pid = await make_project(client, h)
    t = await add_trace(db, pid, duration=120.0)
    # two parallel 100ms tools inside a 120ms trace: sum of spans (200) > trace duration
    add_span(db, t, kind=SpanKind.TOOL, duration=100.0)
    add_span(db, t, kind=SpanKind.TOOL, duration=100.0)
    await db.commit()
    j = await get(client, h, pid, "latency")
    assert j["traces"]["avg_ms"] == 120.0
    tool = next(k for k in j["spans_by_kind"] if k["kind"] == "tool")
    assert tool["count"] == 2 and tool["avg_ms"] == 100.0


async def test_cost_by_model(client, seeded):
    h, pid = seeded
    items = (await get(client, h, pid, "cost/by-model"))["items"]
    by = {(i["provider"], i["model"]): i for i in items}
    assert D(by[("gemini", "g1")]["estimated_cost_usd"]) == D("0.010")
    assert D(by[("openai", "m1")]["estimated_cost_usd"]) == D("0.006")
    assert by[("openai", "m1")]["no_usage_spans"] == 1 and by[("openai", "m1")]["spans"] == 2
    myst = by[("openai", "mystery")]
    assert myst["estimated_cost_usd"] is None and myst["no_pricing_spans"] == 1
    assert items[0]["model"] == "g1"  # most expensive first
    assert items[-1]["model"] == "mystery"  # unknown cost last


async def test_cost_by_agent(client, seeded):
    h, pid = seeded
    items = (await get(client, h, pid, "cost/by-agent"))["items"]
    by = {i["agent_name"]: i for i in items}
    assert D(by["support"]["estimated_cost_usd"]) == D("0.016") and by["support"]["traces"] == 2
    assert by["sales"]["estimated_cost_usd"] is None
    assert by["sales"]["input_tokens"] == 50
    assert [i["agent_name"] for i in items] == ["support", "sales"]


async def test_slowest_traces_ordered_and_limited(client, seeded):
    h, pid = seeded
    j = await get(client, h, pid, "slowest", limit=2)
    assert [(i["name"], i["duration_ms"]) for i in j["items"]] == [("slow", 300.0), ("mid", 200.0)]
    assert j["items"][0]["agent_name"] == "support"


async def test_window_defaults_and_validation(client, alice):
    h, _ = alice
    pid = await make_project(client, h)
    url = f"{P}/{pid}/metrics/summary"
    assert (await client.get(url, headers=h)).status_code == 200  # default: last 7 days
    bad = [
        {"from": TO, "to": FROM},
        {"from": "2026-01-01T00:00:00", "to": "2026-01-02T00:00:00"},  # no timezone
        {"from": "2020-01-01T00:00:00Z", "to": "2026-01-01T00:00:00Z"},  # > 366 days
    ]
    for params in bad:
        assert (await client.get(url, params=params, headers=h)).status_code in (400, 422), params
    s = f"{P}/{pid}/metrics/slowest"
    assert (await client.get(s, params={"limit": 0}, headers=h)).status_code == 422
    assert (await client.get(s, params={"limit": 101}, headers=h)).status_code == 422


async def test_metrics_auth_and_isolation(client, seeded, bob):
    _, pid = seeded
    bh, _ = bob
    for path in ("summary", "latency", "cost/by-model", "cost/by-agent", "slowest"):
        url = f"{P}/{pid}/metrics/{path}"
        assert (await client.get(url, params=Q)).status_code == 401
        assert (await client.get(url, params=Q, headers=bh)).status_code == 404


async def test_slowest_flags_partial_cost_totals(client, seeded):
    h, pid = seeded
    items = {i["name"]: i for i in (await get(client, h, pid, "slowest"))["items"]}
    slow, mid, fast = items["slow"], items["mid"], items["fast"]
    assert slow["cost_complete"] is True and slow["llm_spans_without_price"] == 0
    assert fast["cost_complete"] is True and fast["llm_spans"] == 1  # the tool span isn't counted
    # "mid" has one unpriced model and one call with no usage: its (null) cost is NOT complete
    assert mid["cost_complete"] is False
    assert (mid["llm_spans"], mid["llm_spans_without_price"], mid["llm_spans_without_usage"]) == (
        2,
        1,
        1,
    )


async def test_trace_without_llm_spans_is_not_reported_as_cost_complete(client, db, alice):
    h, _ = alice
    pid = await make_project(client, h)
    t = await add_trace(db, pid, duration=5.0)
    add_span(db, t, kind=SpanKind.TOOL)
    await db.commit()
    item = (await get(client, h, pid, "slowest"))["items"][0]
    assert item["llm_spans"] == 0 and item["cost_complete"] is False
    assert item["total_estimated_cost_usd"] is None
