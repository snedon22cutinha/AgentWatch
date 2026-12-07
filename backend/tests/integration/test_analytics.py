"""Analytics APIs. Rows are seeded directly as TEST data; every expected number is hand-computed."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import text

from app.models import (
    CostStatus,
    Evaluation,
    EvaluationDimension,
    EvaluationStatus,
    Span,
    SpanKind,
    SpanStatus,
    Trace,
    TraceStatus,
)

P = "/api/v1/projects"
D0 = datetime(2026, 3, 2, tzinfo=UTC)  # a Monday
Q = {"from": "2026-03-01T00:00:00Z", "to": "2026-03-05T00:00:00Z"}
REL, CLA, COM, INS = (
    EvaluationDimension.RELEVANCE,
    EvaluationDimension.CLARITY,
    EvaluationDimension.COMPLETENESS,
    EvaluationDimension.INSTRUCTION_FOLLOWING,
)


def h(hours: float) -> datetime:
    return D0 + timedelta(hours=hours)


@pytest.fixture
async def seeded(client, db, alice):
    hdr, _ = alice
    pid = (await client.post(P, json={"name": "an"}, headers=hdr)).json()["id"]
    p = uuid.UUID(pid)

    def trace(hours, duration, status, name):
        t = Trace(
            project_id=p,
            external_trace_id=uuid.uuid4().hex,
            name=name,
            status=status,
            started_at=h(hours),
            duration_ms=duration,
        )
        db.add(t)
        return t

    def span(t, name="chat", kind=SpanKind.LLM, status=SpanStatus.OK, duration=10.0, **kw):
        s = Span(
            trace_id=t.id,
            project_id=p,
            external_span_id=uuid.uuid4().hex,
            name=name,
            kind=kind,
            status=status,
            started_at=t.started_at,
            duration_ms=duration,
            provider=kw.pop("provider", None) if kind == SpanKind.LLM else None,
            model=kw.pop("model", None) if kind == SpanKind.LLM else None,
            **kw,
        )
        db.add(s)
        return s

    ta = trace(1, 100.0, TraceStatus.SUCCESS, "a")
    tb = trace(2, 200.0, TraceStatus.SUCCESS, "b")
    tc = trace(25, 300.0, TraceStatus.ERROR, "c")
    td = trace(26, 400.0, TraceStatus.SUCCESS, "d")
    te = trace(49, 500.0, TraceStatus.SUCCESS, "e")
    tf = trace(50, None, TraceStatus.RUNNING, "f")
    tout = trace(-24 * 5, 999.0, TraceStatus.ERROR, "outside")  # before the window
    await db.flush()

    E = CostStatus.ESTIMATED
    sa = span(
        ta,
        provider="openai",
        model="m1",
        input_tokens=1000,
        output_tokens=500,
        estimated_cost_usd=D("0.006"),
        cost_status=E,
    )
    sb = span(
        tb,
        provider="openai",
        model="m1",
        input_tokens=2000,
        output_tokens=100,
        estimated_cost_usd=D("0.004"),
        cost_status=E,
        reported_cost_usd=D("0.0045"),
    )
    sc = span(
        tc,
        provider="gemini",
        model="m2",
        input_tokens=500,
        output_tokens=500,
        total_tokens=1200,
        cost_status=CostStatus.NO_PRICING,
        status=SpanStatus.ERROR,
    )
    span(td, provider="openai", model="m1", cost_status=CostStatus.NO_USAGE)
    se = span(
        te,
        provider="gemini",
        model="m2",
        input_tokens=100,
        output_tokens=50,
        cost_status=CostStatus.NO_PRICING,
    )
    span(te, "search", SpanKind.TOOL, duration=40.0)
    span(tf, "search", SpanKind.TOOL, duration=60.0)
    span(te, "crm", SpanKind.API, SpanStatus.ERROR, duration=100.0)
    span(
        tout,
        provider="openai",
        model="m1",
        input_tokens=10**6,
        output_tokens=10**6,
        estimated_cost_usd=D("99"),
        cost_status=E,
    )
    await db.flush()

    def ev(span_, dim, score, status=EvaluationStatus.COMPLETED, trace_=None):
        db.add(
            Evaluation(
                project_id=p,
                trace_id=span_.trace_id if span_ else trace_.id,
                span_id=span_.id if span_ else None,
                dimension=dim,
                score=score,
                evaluator="judge",
                evaluator_version="1",
                status=status,
            )
        )

    ev(sa, REL, 0.9)
    ev(sb, REL, 0.7)
    ev(sc, REL, 0.5)
    ev(sa, CLA, 0.8)
    ev(se, COM, None, EvaluationStatus.FAILED)  # failed: ignored
    ev(sb, COM, 0.1, EvaluationStatus.PENDING)  # pending: ignored
    ev(None, INS, 1.0, trace_=te)  # trace-level evaluation
    await db.commit()
    return hdr, pid


async def get(client, seeded, path, expect=200, **params):
    hdr, pid = seeded
    r = await client.get(f"{P}/{pid}/analytics/{path}", params={**Q, **params}, headers=hdr)
    assert r.status_code == expect, r.text
    return r.json()


# -- summary ----------------------------------------------------------------------------------


async def test_summary_exact_numbers(client, seeded):
    j = await get(client, seeded, "summary")
    assert j["traces"] == {"total": 6, "success": 4, "error": 1, "running": 1, "success_rate": 0.8}
    assert j["span_errors"] == 2  # the failed llm call and the crm call
    lat = j["latency"]
    assert (lat["count"], lat["avg_ms"], lat["p50_ms"], lat["max_ms"]) == (5, 300.0, 300.0, 500.0)
    assert lat["p95_ms"] == pytest.approx(480.0) and lat["p99_ms"] == pytest.approx(496.0)
    tk = j["tokens"]
    assert (tk["input_tokens"], tk["output_tokens"]) == (3600, 1150)
    assert tk["total_tokens"] == 1500 + 2100 + 1200 + 150  # provider total preferred, else in+out
    c = j["cost"]
    assert D(c["estimated_cost_usd"]) == D("0.010") and D(c["reported_cost_usd"]) == D("0.0045")
    assert (c["estimated_spans"], c["no_pricing_spans"], c["no_usage_spans"]) == (2, 2, 1)
    assert j["unknown_cost_spans"] == 3  # excluded from the total, not counted as free


async def test_summary_quality_only_four_dimensions_and_only_scored_completed(client, seeded):
    q = (await get(client, seeded, "summary"))["quality"]
    assert [d["dimension"] for d in q] == [
        "relevance",
        "clarity",
        "completeness",
        "instruction_following",
    ]
    by = {d["dimension"]: d for d in q}
    assert by["relevance"]["avg_score"] == pytest.approx(0.7) and by["relevance"]["count"] == 3
    assert by["clarity"]["avg_score"] == pytest.approx(0.8)
    assert by["completeness"] == {"dimension": "completeness", "avg_score": None, "count": 0}
    assert by["instruction_following"]["avg_score"] == 1.0  # trace-level evaluation counted


async def test_empty_window_gives_null_not_zero(client, seeded):
    j = await get(
        client, seeded, "summary", **{"from": "2025-01-01T00:00:00Z", "to": "2025-01-02T00:00:00Z"}
    )
    assert j["traces"]["total"] == 0 and j["traces"]["success_rate"] is None
    assert j["latency"]["avg_ms"] is None and j["tokens"]["total_tokens"] is None
    assert j["cost"]["estimated_cost_usd"] is None and j["unknown_cost_spans"] == 0
    assert all(d["avg_score"] is None for d in j["quality"])


# -- time series ------------------------------------------------------------------------------


async def series(client, seeded, metric, **kw):
    j = await get(client, seeded, "timeseries", metric=metric, **kw)
    return [p["value"] for p in j["points"]], j


@pytest.mark.parametrize(
    "metric,expected",
    [
        ("traces", [0, 2, 2, 2]),
        ("errors", [0, 0, 1, 0]),
        ("success_rate", [None, 1.0, 0.5, 1.0]),  # running traces don't count as finished
        ("latency_p95", [None, 195.0, 395.0, 500.0]),
        ("tokens", [None, 3600, 1200, 150]),
        ("cost", [None, 0.010, None, None]),  # unpriced days are unknown, not 0
    ],
)
async def test_timeseries_daily(client, seeded, metric, expected):
    vals, j = await series(client, seeded, metric)
    assert len(vals) == 4
    for got, want in zip(vals, expected, strict=True):
        assert got == (pytest.approx(want) if want is not None else None)
    starts = [p["bucket_start"] for p in j["points"]]
    assert starts[0].startswith("2026-03-01T00:00:00") and starts[3].startswith(
        "2026-03-04T00:00:00"
    )


async def test_timeseries_hour_and_week_buckets(client, seeded):
    vals, _ = await series(
        client,
        seeded,
        "traces",
        interval="hour",
        **{"from": "2026-03-02T00:00:00Z", "to": "2026-03-02T04:30:00Z"},
    )
    assert vals == [0, 1, 1, 0, 0]  # 00,01,02,03,04 (partial last bucket included)
    vals, j = await series(client, seeded, "traces", interval="week")
    assert vals == [0, 6]  # weeks start on Monday: Feb 23 and Mar 2
    assert j["points"][1]["bucket_start"].startswith("2026-03-02T00:00:00")


async def test_timeseries_limits_and_validation(client, seeded):
    await get(client, seeded, "timeseries", expect=422, metric="bogus")
    await get(client, seeded, "timeseries", expect=422, metric="traces", interval="minute")
    await get(client, seeded, "timeseries", expect=422)  # metric required
    await get(
        client,
        seeded,
        "timeseries",
        expect=400,
        metric="traces",
        interval="hour",
        **{"from": "2026-01-01T00:00:00Z", "to": "2026-03-01T00:00:00Z"},
    )  # > 1000 buckets


# -- breakdown --------------------------------------------------------------------------------


def by_key(j):
    return {i["key"]: i for i in j["items"]}


async def test_breakdown_by_model(client, seeded):
    j = await get(client, seeded, "breakdown", by="model")
    rows = by_key(j)
    m1, m2 = rows["m1"], rows["m2"]
    assert (m1["provider"], m1["count"], m1["input_tokens"], m1["output_tokens"]) == (
        "openai",
        3,
        3000,
        600,
    )
    assert m1["estimated_cost_usd"] == pytest.approx(0.010) and m1["no_usage_spans"] == 1
    assert m1["reported_cost_usd"] == pytest.approx(0.0045)
    assert (m2["count"], m2["error_count"], m2["error_rate"]) == (2, 1, 0.5)
    assert m2["estimated_cost_usd"] is None and m2["no_pricing_spans"] == 2
    assert m2["total_tokens"] == 1350
    assert [i["key"] for i in j["items"]] == ["m1", "m2"]  # most calls first


async def test_breakdown_by_tool_has_calls_latency_and_failure_rate(client, seeded):
    rows = by_key(await get(client, seeded, "breakdown", by="tool"))
    assert set(rows) == {"search", "crm"}  # tools and API calls only
    s, c = rows["search"], rows["crm"]
    assert (s["count"], s["avg_ms"], s["error_rate"], s["kind"]) == (2, 50.0, 0.0, "tool")
    assert (c["count"], c["error_rate"], c["kind"], c["max_ms"]) == (1, 1.0, "api", 100.0)
    assert s["input_tokens"] is None  # tools have no tokens: unknown, not 0


async def test_breakdown_by_span_name_and_status(client, seeded):
    rows = by_key(await get(client, seeded, "breakdown", by="span_name"))
    assert (rows["chat"]["count"], rows["search"]["count"], rows["crm"]["count"]) == (5, 2, 1)
    st = by_key(await get(client, seeded, "breakdown", by="status"))
    assert (st["success"]["count"], st["error"]["count"], st["running"]["count"]) == (4, 1, 1)
    assert st["error"]["error_rate"] == 1.0 and st["success"]["avg_ms"] == pytest.approx(300.0)
    assert st["success"]["error_count"] == 0


async def test_breakdown_limit_and_validation(client, seeded):
    assert len((await get(client, seeded, "breakdown", by="span_name", limit=1))["items"]) == 1
    await get(client, seeded, "breakdown", expect=422, by="nope")
    await get(client, seeded, "breakdown", expect=422)
    await get(client, seeded, "breakdown", expect=422, by="model", limit=0)
    assert (
        await get(
            client,
            seeded,
            "breakdown",
            by="model",
            **{"from": "2025-01-01T00:00:00Z", "to": "2025-01-02T00:00:00Z"},
        )
    )["items"] == []


# -- quality ----------------------------------------------------------------------------------


async def test_quality_overall_over_time_and_per_model(client, seeded):
    j = await get(client, seeded, "quality")
    overall = {d["dimension"]: d for d in j["overall"]}
    assert overall["relevance"]["count"] == 3 and len(j["overall"]) == 4
    series_ = {(p["bucket_start"][:10], p["dimension"]): p for p in j["timeseries"]}
    assert series_[("2026-03-02", "relevance")]["avg_score"] == pytest.approx(0.8)
    assert series_[("2026-03-02", "relevance")]["count"] == 2
    assert series_[("2026-03-03", "relevance")]["avg_score"] == 0.5
    assert series_[("2026-03-04", "instruction_following")]["avg_score"] == 1.0
    assert ("2026-03-01", "relevance") not in series_  # no empty/fabricated buckets
    models = {(m["model"], m["dimension"]): m for m in j["by_model"]}
    assert models[("m1", "relevance")]["avg_score"] == pytest.approx(0.8)
    assert models[("m1", "relevance")]["count"] == 2
    assert models[("m2", "relevance")]["avg_score"] == 0.5
    assert models[("m1", "clarity")]["avg_score"] == pytest.approx(0.8)
    assert models[(None, "instruction_following")]["provider"] is None  # trace-level
    assert {k[1] for k in models} <= {
        "relevance",
        "clarity",
        "completeness",
        "instruction_following",
    }


async def test_quality_empty_and_validation(client, seeded):
    j = await get(
        client, seeded, "quality", **{"from": "2025-01-01T00:00:00Z", "to": "2025-01-02T00:00:00Z"}
    )
    assert j["timeseries"] == [] and j["by_model"] == []
    assert all(d["avg_score"] is None for d in j["overall"])
    await get(client, seeded, "quality", expect=422, interval="year")


# -- auth, isolation, windows -----------------------------------------------------------------


@pytest.mark.parametrize(
    "path,params",
    [
        ("summary", {}),
        ("timeseries", {"metric": "traces"}),
        ("breakdown", {"by": "model"}),
        ("quality", {}),
    ],
)
async def test_auth_and_isolation(client, seeded, bob, path, params):
    _, pid = seeded
    url = f"{P}/{pid}/analytics/{path}"
    assert (await client.get(url, params={**Q, **params})).status_code == 401
    assert (await client.get(url, params={**Q, **params}, headers=bob[0])).status_code == 404
    mine = (await client.post(P, json={"name": "bobs"}, headers=bob[0])).json()["id"]
    r = await client.get(f"{P}/{mine}/analytics/{path}", params={**Q, **params}, headers=bob[0])
    assert r.status_code == 200  # his own project is empty: none of Alice's data leaks in
    body = r.json()
    if path == "summary":
        assert body["traces"]["total"] == 0 and body["tokens"]["total_tokens"] is None
    if path == "breakdown":
        assert body["items"] == []


async def test_window_validation_and_default(client, seeded):
    hdr, pid = seeded
    url = f"{P}/{pid}/analytics/summary"
    assert (await client.get(url, headers=hdr)).status_code == 200  # default: last 7 days
    for params in (
        {"from": "2026-03-05T00:00:00Z", "to": "2026-03-01T00:00:00Z"},
        {"from": "2026-03-01T00:00:00", "to": "2026-03-02T00:00:00"},
        {"from": "2020-01-01T00:00:00Z", "to": "2026-03-01T00:00:00Z"},
    ):
        assert (await client.get(url, params=params, headers=hdr)).status_code == 400


async def test_summary_agrees_with_existing_metrics_api(client, seeded):
    hdr, pid = seeded
    a = await get(client, seeded, "summary")
    m = (await client.get(f"{P}/{pid}/metrics/summary", params=Q, headers=hdr)).json()
    assert a["tokens"] == m["tokens"] and a["cost"] == m["cost"]
    assert a["latency"] == m["trace_latency"]


async def test_planner_uses_indexes_for_window_scans(db, client, seeded):
    _, pid = seeded
    await db.execute(text("SET enable_seqscan = off"))
    for sql in (
        f"SELECT 1 FROM traces WHERE project_id = '{pid}' AND started_at >= now() - interval '7 days'",
        f"SELECT 1 FROM spans WHERE project_id = '{pid}' AND started_at >= now() - interval '7 days'",
    ):
        plan = "\n".join(r[0] for r in await db.execute(text("EXPLAIN " + sql)))
        assert "Index" in plan and "Seq Scan" not in plan, plan


# -- per-model time series and low scores (used by the dashboard) -----------------------------


async def test_timeseries_filtered_by_model(client, seeded):
    m1, _ = await series(client, seeded, "tokens", model="m1", provider="openai")
    assert m1 == [None, 3600, None, None]
    m2, _ = await series(client, seeded, "tokens", model="m2")
    assert m2 == [None, None, 1200, 150]
    unpriced, _ = await series(client, seeded, "cost", model="m2", provider="gemini")
    assert unpriced == [None, None, None, None]  # unknown, never 0
    wrong_provider, _ = await series(client, seeded, "tokens", model="m1", provider="gemini")
    assert wrong_provider == [None, None, None, None]


async def test_timeseries_model_filter_rejected_for_trace_metrics(client, seeded):
    await get(client, seeded, "timeseries", 400, metric="traces", model="m1")


async def test_low_scores_worst_first_and_only_completed(client, seeded):
    j = await get(client, seeded, "quality/low-scores", max_score=0.7)
    assert j["total"] == 2  # the pending 0.1 and the failed row are not scores
    assert [(r["dimension"], r["score"], r["model"]) for r in j["items"]] == [
        ("relevance", 0.5, "m2"),
        ("relevance", 0.7, "m1"),
    ]
    first = j["items"][0]
    assert first["trace_name"] == "c" and first["span_name"] == "chat" and first["trace_id"]


async def test_low_scores_filters_paging_and_trace_level(client, seeded):
    every = await get(client, seeded, "quality/low-scores", max_score=1, limit=2, offset=4)
    assert every["total"] == 5 and len(every["items"]) == 1
    assert every["items"][0]["span_id"] is None and every["items"][0]["trace_name"] == "e"
    clarity = await get(client, seeded, "quality/low-scores", max_score=1, dimension="clarity")
    assert [r["score"] for r in clarity["items"]] == [0.8]
    await get(client, seeded, "quality/low-scores", 422, max_score=2)
    await get(client, seeded, "quality/low-scores", 422, dimension="hallucination")


async def test_low_scores_hidden_from_other_users(client, seeded, bob):
    _, pid = seeded
    url = f"{P}/{pid}/analytics/quality/low-scores"
    assert (await client.get(url, headers=bob[0])).status_code == 404
    assert (await client.get(url)).status_code == 401
