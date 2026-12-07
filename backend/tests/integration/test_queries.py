"""Query APIs: trace list/detail, span list, error log. Data goes in through the real ingest
endpoint, so these tests also prove the query side agrees with what ingestion stores."""

from __future__ import annotations

import uuid
from datetime import timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import event, text

from app.models import Evaluation, EvaluationDimension, EvaluationStatus
from tests.integration.test_ingest import (
    T0,
    P,
    iso,
    llm,
    sid,
    span,
    tid,
    trace,
)

URL = "/api/v1/ingest/batch"
Z = "2026-01-01T00:00:00Z"


@pytest.fixture
async def env(client, alice):
    h, _ = alice
    pid = (await client.post(P, json={"name": "q"}, headers=h)).json()["id"]
    key = (await client.post(f"{P}/{pid}/api-keys", json={"name": "k"}, headers=h)).json()
    raw = key.get("key") or key["raw_key"]
    await client.post(
        f"{P}/{pid}/pricing",
        headers=h,
        json={
            "provider": "openai",
            "model": "m1",
            "input_price_per_mtok": "2",
            "output_price_per_mtok": "8",
            "effective_from": Z,
        },
    )
    return {"h": h, "pid": pid, "kh": {"X-AgentWatch-Key": raw}}


async def ingest(client, env, traces=(), spans=()):
    r = await client.post(
        URL, json={"traces": list(traces), "spans": list(spans)}, headers=env["kh"]
    )
    assert r.status_code == 202, r.text
    assert r.json()["rejected_count"] == 0, r.json()


def at(hours: float):
    return T0 + timedelta(hours=hours)


def tr(trace_id, hours, name, *, duration=100.0, agent="support", **kw):
    started = at(hours)
    base = dict(
        name=name,
        agent_name=agent,
        started_at=iso(started),
        ended_at=None if duration is None else iso(started + timedelta(milliseconds=duration)),
        duration_ms=duration,
    )
    base.update(kw)
    return trace(trace_id, **base)


def sp(trace_id, hours, span_id=None, **kw):
    kw.setdefault("started_at", iso(at(hours) + timedelta(milliseconds=10)))
    kw.setdefault("ended_at", iso(at(hours) + timedelta(milliseconds=50)))
    return span(trace_id, span_id, **kw)


def lm(trace_id, hours, **kw):
    kw.setdefault("started_at", iso(at(hours) + timedelta(milliseconds=10)))
    kw.setdefault("ended_at", iso(at(hours) + timedelta(milliseconds=50)))
    return llm(trace_id, **kw)


@pytest.fixture
async def data(client, env):
    """Five traces with distinct, hand-picked properties."""
    ids = {k: tid() for k in ("t1", "t2", "t3", "t4", "t5")}
    await ingest(
        client,
        env,
        [
            tr(
                ids["t1"],
                0,
                "alpha-support",
                duration=100.0,
                user_id="u1",
                attributes={"env": "prod", "tier": "gold"},
            ),
            tr(
                ids["t2"],
                1,
                "beta-sales",
                duration=300.0,
                agent="sales",
                status="error",
                user_id="u2",
                session_id="s1",
                attributes={"env": "staging"},
                error={"type": "ValueError", "message": "bad input 7", "stack_trace": "tb1"},
            ),
            tr(ids["t3"], 2, "alpha-refund", duration=200.0, attributes={"env": "prod"}),
            tr(ids["t4"], 3, "100%_off", duration=None, agent="sales"),
            tr(ids["t5"], 4, "gamma", duration=200.0),
        ],
        [
            lm(ids["t1"], 0, name="llm-1"),  # m1: priced, 1000/500 -> 0.006
            sp(ids["t1"], 0, name="search"),
            lm(
                ids["t2"],
                1,
                model="m2",
                status="error",
                name="llm-2",
                error={
                    "type": "TimeoutError",
                    "message": "timed out after 5s",
                    "stack_trace": "tb2",
                },
            ),
            lm(
                ids["t3"], 2, input_tokens=None, output_tokens=None, usage_source=None, name="llm-3"
            ),
            sp(ids["t5"], 4, name="tool-5", kind="tool"),
        ],
    )
    return ids


async def get(client, env, path, expect=200, **params):
    r = await client.get(f"{P}/{env['pid']}/{path}", params=params, headers=env["h"])
    assert r.status_code == expect, r.text
    return r.json()


async def names(client, env, **params):
    return [i["name"] for i in (await get(client, env, "traces", **params))["items"]]


# -- trace list: content ----------------------------------------------------------------------


async def test_trace_list_content_reflects_persisted_telemetry(client, env, data):
    j = await get(client, env, "traces", include_total=True)
    assert j["total"] == 5 and j["limit"] == 50 and j["next_cursor"] is None
    by = {i["name"]: i for i in j["items"]}
    a = by["alpha-support"]
    assert a["id"] and a["external_trace_id"] == data["t1"] and a["agent"]["name"] == "support"
    assert (a["total_input_tokens"], a["total_output_tokens"]) == (1000, 500)
    assert D(a["total_estimated_cost_usd"]) == D("0.006")
    assert a["span_count"] == 2 and a["models"] == ["m1"] and a["status"] == "success"
    assert a["attributes"] == {"env": "prod", "tier": "gold"} and a["user_identifier"] == "u1"
    assert a["llm_spans"] == 1 and a["cost_complete"] is True
    b = by["beta-sales"]  # span error + trace error, unpriced model
    assert b["error_count"] == 2 and b["status"] == "error" and b["models"] == ["m2"]
    assert b["total_estimated_cost_usd"] is None and b["cost_complete"] is False
    assert b["llm_spans_without_price"] == 1
    c = by["alpha-refund"]  # LLM call without usage
    assert c["total_input_tokens"] is None and c["llm_spans_without_usage"] == 1
    d = by["100%_off"]  # nothing known: nulls, no spans
    assert d["duration_ms"] is None and d["span_count"] == 0 and d["cost_complete"] is False
    assert d["models"] == []
    assert by["gamma"]["span_count"] == 1 and by["gamma"]["llm_spans"] == 0


async def test_default_order_is_newest_first(client, env, data):
    assert await names(client, env) == [
        "gamma",
        "100%_off",
        "alpha-refund",
        "beta-sales",
        "alpha-support",
    ]
    assert (await names(client, env, order="asc"))[0] == "alpha-support"


# -- trace list: filters ----------------------------------------------------------------------


@pytest.mark.parametrize(
    "params,expected",
    [
        ({"status": "error"}, {"beta-sales"}),
        (
            {"status": ["error", "success"]},
            {"alpha-support", "beta-sales", "alpha-refund", "100%_off", "gamma"},
        ),
        ({"name": "ALPHA"}, {"alpha-support", "alpha-refund"}),
        ({"name": "%"}, {"100%_off"}),  # LIKE wildcards are literal
        ({"name": "_"}, {"100%_off"}),
        ({"name": "nomatch"}, set()),
        ({"model": "m1"}, {"alpha-support", "alpha-refund"}),
        ({"model": "m2"}, {"beta-sales"}),
        ({"min_duration_ms": 200}, {"beta-sales", "alpha-refund", "gamma"}),
        ({"max_duration_ms": 200}, {"alpha-support", "alpha-refund", "gamma"}),
        ({"min_duration_ms": 150, "max_duration_ms": 250}, {"alpha-refund", "gamma"}),
        ({"has_error": True}, {"beta-sales"}),
        ({"has_error": False}, {"alpha-support", "alpha-refund", "100%_off", "gamma"}),
        ({"user_id": "u2"}, {"beta-sales"}),
        ({"session_id": "s1"}, {"beta-sales"}),
        ({"tag": "tier"}, {"alpha-support"}),
        ({"tag": "env:prod"}, {"alpha-support", "alpha-refund"}),
        ({"tag": ["env:prod", "tier:gold"]}, {"alpha-support"}),  # ANDed
        ({"tag": "env:nope"}, set()),
        ({"tag": "env:prod", "status": "error"}, set()),
        ({"from": iso(at(1)), "to": iso(at(3))}, {"beta-sales", "alpha-refund"}),  # to exclusive
    ],
)
async def test_trace_filters(client, env, data, params, expected):
    assert set(await names(client, env, **params)) == expected


async def test_agent_filter(client, env, data):
    agents = {
        i["agent"]["name"]: i["agent"]["id"]
        for i in (await get(client, env, "traces"))["items"]
        if i["agent"]
    }
    assert set(await names(client, env, agent_id=agents["sales"])) == {"beta-sales", "100%_off"}


async def test_sql_injection_in_filters_is_inert(client, env, data):
    for params in (
        {"name": "'; DROP TABLE traces; --"},
        {"tag": "a'b:c\"d"},
        {"model": "x' OR '1'='1"},
    ):
        assert await names(client, env, **params) == []
    assert len(await names(client, env)) == 5


# -- trace list: sorting & pagination ---------------------------------------------------------


async def test_sort_by_duration_puts_nulls_last_and_breaks_ties_by_id(client, env, data):
    desc = (await get(client, env, "traces", sort="duration_ms", order="desc"))["items"]
    assert [i["duration_ms"] for i in desc] == [300.0, 200.0, 200.0, 100.0, None]
    tied = [i["id"] for i in desc if i["duration_ms"] == 200.0]
    assert tied == sorted(tied)
    asc = (await get(client, env, "traces", sort="duration_ms", order="asc"))["items"]
    assert [i["duration_ms"] for i in asc] == [100.0, 200.0, 200.0, 300.0, None]


@pytest.mark.parametrize(
    "sort,key",
    [("cost", "total_estimated_cost_usd"), ("error_count", "error_count"), ("name", "name")],
)
async def test_other_sorts_are_ordered(client, env, data, sort, key):
    items = (await get(client, env, "traces", sort=sort, order="desc"))["items"]
    vals = [i[key] for i in items]
    known = [v for v in vals if v is not None]
    if key == "total_estimated_cost_usd":
        known = [D(v) for v in known]
    assert known == sorted(known, reverse=True)
    assert vals[: len(known)] == [v for v in vals if v is not None]  # NULLs only at the end


@pytest.mark.parametrize("sort", ["started_at", "duration_ms", "cost", "error_count", "name"])
@pytest.mark.parametrize("order", ["asc", "desc"])
@pytest.mark.parametrize("limit", [1, 2])
async def test_cursor_pagination_walks_every_row_once_in_order(
    client, env, data, sort, order, limit
):
    full = [i["id"] for i in (await get(client, env, "traces", sort=sort, order=order))["items"]]
    seen: list[str] = []
    cursor = None
    for _ in range(10):
        params = {"sort": sort, "order": order, "limit": limit}
        if cursor:
            params["cursor"] = cursor
        page = await get(client, env, "traces", **params)
        assert len(page["items"]) <= limit
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if cursor is None:
            break
    assert seen == full and len(set(seen)) == 5


async def test_pagination_is_stable_when_new_data_arrives(client, env, data):
    page1 = await get(client, env, "traces", limit=2)
    await ingest(client, env, [tr(tid(), 9, "newest")])  # newer than everything
    page2 = await get(client, env, "traces", limit=2, cursor=page1["next_cursor"])
    page3 = await get(client, env, "traces", limit=2, cursor=page2["next_cursor"])
    ids = [i["id"] for p in (page1, page2, page3) for i in p["items"]]
    assert len(ids) == len(set(ids)) == 5  # no duplicates, nothing skipped, "newest" not injected
    assert [i["name"] for i in page1["items"] + page2["items"] + page3["items"]][0] == "gamma"


async def test_pagination_with_filters_and_total(client, env, data):
    p1 = await get(client, env, "traces", **{"tag": "env:prod"}, limit=1, include_total=True)
    assert p1["total"] == 2 and p1["next_cursor"] is not None
    p2 = await get(client, env, "traces", **{"tag": "env:prod"}, limit=1, cursor=p1["next_cursor"])
    assert p2["next_cursor"] is None and p2["items"][0]["id"] != p1["items"][0]["id"]
    assert p2["total"] is None  # only on request


# -- trace list: validation ---------------------------------------------------------------------


@pytest.mark.parametrize(
    "params,code",
    [
        ({"cursor": "garbage"}, 400),
        ({"cursor": "e30"}, 400),  # valid base64/JSON, wrong shape
        ({"sort": "bogus"}, 400),
        ({"limit": 0}, 422),
        ({"limit": 101}, 422),
        ({"order": "sideways"}, 422),
        ({"status": "nope"}, 422),
        ({"min_duration_ms": -1}, 422),
        ({"min_duration_ms": 5, "max_duration_ms": 1}, 400),
        ({"from": "2026-01-01T00:00:00"}, 400),  # no timezone
        ({"from": "2026-02-01T00:00:00Z", "to": "2026-01-01T00:00:00Z"}, 400),
        ({"tag": ":novalue"}, 400),
        ({"agent_id": "not-a-uuid"}, 422),
    ],
)
async def test_trace_list_validation(client, env, data, params, code):
    await get(client, env, "traces", expect=code, **params)


async def test_cursor_cannot_be_reused_with_another_sort(client, env, data):
    page = await get(client, env, "traces", limit=1)
    await get(
        client, env, "traces", expect=400, limit=1, sort="duration_ms", cursor=page["next_cursor"]
    )
    await get(client, env, "traces", expect=400, limit=1, order="asc", cursor=page["next_cursor"])


async def test_empty_project_lists_are_empty_not_errors(client, env):
    assert (await get(client, env, "traces"))["items"] == []
    assert (await get(client, env, "spans"))["items"] == []
    assert (await get(client, env, "errors"))["items"] == []


# -- trace detail ---------------------------------------------------------------------------


async def test_trace_detail_builds_the_span_tree(client, env):
    t = tid()
    root, a, a1, b, orphan = (sid() for _ in range(5))
    await ingest(
        client,
        env,
        [tr(t, 0, "tree", duration=1000.0, input="in", output="out", error=None)],
        [  # sent out of order on purpose
            sp(
                t,
                0,
                a1,
                name="a1",
                parent_span_id=a,
                started_at=iso(at(0) + timedelta(milliseconds=30)),
            ),
            sp(
                t,
                0,
                b,
                name="b",
                parent_span_id=root,
                started_at=iso(at(0) + timedelta(milliseconds=40)),
            ),
            sp(
                t,
                0,
                a,
                name="a",
                parent_span_id=root,
                started_at=iso(at(0) + timedelta(milliseconds=20)),
            ),
            sp(
                t,
                0,
                root,
                name="root",
                kind="agent",
                started_at=iso(at(0) + timedelta(milliseconds=5)),
            ),
            sp(
                t,
                0,
                orphan,
                name="orphan",
                parent_span_id="deadbeefdeadbeef",
                started_at=iso(at(0) + timedelta(milliseconds=50)),
            ),
        ],
    )
    tid_ = (await get(client, env, "traces"))["items"][0]["id"]
    r = await client.get(f"/api/v1/traces/{tid_}", headers=env["h"])
    assert r.status_code == 200, r.text
    j = r.json()
    assert [(s["name"], s["depth"]) for s in j["spans"]] == [
        ("root", 0),
        ("a", 1),
        ("a1", 2),
        ("b", 1),
        ("orphan", 0),
    ]
    by = {s["name"]: s for s in j["spans"]}
    assert by["a"]["parent_span_id"] == by["root"]["id"]
    assert (
        by["orphan"]["parent_span_id"] is None
        and by["orphan"]["external_parent_span_id"] == "deadbeefdeadbeef"
    )
    assert by["a1"]["offset_ms"] == pytest.approx(30.0, abs=0.01)
    assert j["input"] == "in" and j["output"] == "out" and j["spans_truncated"] is False
    assert j["span_count"] == 5 and j["duration_ms"] == 1000.0


async def test_trace_detail_cost_usage_and_errors(client, env, data):
    items = {i["name"]: i["id"] for i in (await get(client, env, "traces"))["items"]}
    a = (await client.get(f"/api/v1/traces/{items['alpha-support']}", headers=env["h"])).json()
    llm_span = next(s for s in a["spans"] if s["name"] == "llm-1")
    assert (llm_span["input_tokens"], llm_span["output_tokens"]) == (1000, 500)
    assert (
        D(llm_span["estimated_cost_usd"]) == D("0.006") and llm_span["cost_status"] == "estimated"
    )
    assert llm_span["pricing_version"] == 1 and llm_span["cost_details"]["pricing"]["model"] == "m1"
    assert llm_span["reported_cost_usd"] is None and llm_span["usage_source"] == "openai"
    assert a["cost_complete"] is True and a["error"] is None

    b = (await client.get(f"/api/v1/traces/{items['beta-sales']}", headers=env["h"])).json()
    assert b["error"]["error_type"] == "ValueError" and b["error"]["stack_trace"] == "tb1"
    err_span = b["spans"][0]
    assert err_span["status"] == "error" and err_span["error"]["error_type"] == "TimeoutError"
    assert err_span["cost_status"] == "no_pricing" and err_span["estimated_cost_usd"] is None
    assert b["cost_complete"] is False

    c = (await client.get(f"/api/v1/traces/{items['alpha-refund']}", headers=env["h"])).json()
    assert c["spans"][0]["input_tokens"] is None and c["spans"][0]["cost_status"] == "no_usage"

    d = (await client.get(f"/api/v1/traces/{items['100%_off']}", headers=env["h"])).json()
    assert d["spans"] == [] and d["duration_ms"] is None


async def test_trace_detail_includes_evaluations(client, db, env, data):
    from sqlalchemy import select

    from app.models import Span

    items = {i["name"]: i["id"] for i in (await get(client, env, "traces"))["items"]}
    span_row = await db.scalar(select(Span).where(Span.name == "llm-1"))
    db.add_all(
        [
            Evaluation(
                project_id=uuid.UUID(env["pid"]),
                trace_id=span_row.trace_id,
                span_id=span_row.id,
                dimension=EvaluationDimension.RELEVANCE,
                score=0.9,
                rationale="on topic",
                evaluator="judge",
                evaluator_version="1",
                status=EvaluationStatus.COMPLETED,
            ),
            Evaluation(
                project_id=uuid.UUID(env["pid"]),
                trace_id=span_row.trace_id,
                span_id=None,
                dimension=EvaluationDimension.CLARITY,
                score=0.5,
                evaluator="judge",
                evaluator_version="1",
                status=EvaluationStatus.COMPLETED,
            ),
        ]
    )
    await db.commit()
    j = (await client.get(f"/api/v1/traces/{items['alpha-support']}", headers=env["h"])).json()
    assert [e["dimension"] for e in j["evaluations"]] == ["clarity"]  # trace-level only
    on_span = next(s for s in j["spans"] if s["name"] == "llm-1")["evaluations"]
    assert [(e["dimension"], e["score"]) for e in on_span] == [("relevance", 0.9)]


async def test_span_parent_cycles_do_not_lose_spans(client, env):
    t, x, y = tid(), sid(), sid()
    await ingest(
        client,
        env,
        [tr(t, 0, "cyc")],
        [sp(t, 0, x, name="x", parent_span_id=y), sp(t, 0, y, name="y", parent_span_id=x)],
    )
    tid_ = (await get(client, env, "traces"))["items"][0]["id"]
    j = (await client.get(f"/api/v1/traces/{tid_}", headers=env["h"])).json()
    assert sorted(s["name"] for s in j["spans"]) == ["x", "y"]


async def test_trace_detail_truncates_huge_traces(client, env, monkeypatch):
    from app.services import query

    monkeypatch.setattr(query, "MAX_DETAIL_SPANS", 2)
    t = tid()
    await ingest(client, env, [tr(t, 0, "big")], [sp(t, 0) for _ in range(4)])
    tid_ = (await get(client, env, "traces"))["items"][0]["id"]
    j = (await client.get(f"/api/v1/traces/{tid_}", headers=env["h"])).json()
    assert len(j["spans"]) == 2 and j["spans_truncated"] is True and j["span_count"] == 4


async def test_trace_detail_404_and_auth(client, env, data, bob):
    tid_ = (await get(client, env, "traces"))["items"][0]["id"]
    url = f"/api/v1/traces/{tid_}"
    assert (await client.get(url)).status_code == 401
    assert (await client.get(url, headers=bob[0])).status_code == 404
    missing = await client.get(f"/api/v1/traces/{uuid.uuid4()}", headers=env["h"])
    assert missing.status_code == 404
    assert (await client.get(url, headers=bob[0])).json() == missing.json()  # indistinguishable
    assert (await client.get("/api/v1/traces/not-a-uuid", headers=env["h"])).status_code == 422


# -- span list --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "params,expected",
    [
        ({"kind": "llm"}, {"llm-1", "llm-2", "llm-3"}),
        ({"kind": ["tool", "llm"]}, {"llm-1", "llm-2", "llm-3", "search", "tool-5"}),
        ({"status": "error"}, {"llm-2"}),
        ({"name": "LLM-"}, {"llm-1", "llm-2", "llm-3"}),
        ({"name": "%"}, set()),
        ({"model": "m1"}, {"llm-1", "llm-3"}),
        ({"model": "m2"}, {"llm-2"}),
        ({"min_duration_ms": 1}, {"llm-1", "llm-2", "llm-3", "search", "tool-5"}),
        ({"max_duration_ms": 1}, set()),
        ({"from": iso(at(1)), "to": iso(at(3))}, {"llm-2", "llm-3"}),
    ],
)
async def test_span_filters(client, env, data, params, expected):
    items = (await get(client, env, "spans", **params))["items"]
    assert {i["name"] for i in items} == expected


async def test_span_list_content_filter_by_trace_and_error_type(client, env, data):
    all_spans = await get(client, env, "spans", include_total=True)
    assert all_spans["total"] == 5
    by = {i["name"]: i for i in all_spans["items"]}
    assert by["llm-2"]["error_type"] == "TimeoutError" and by["llm-1"]["error_type"] is None
    assert (
        D(by["llm-1"]["estimated_cost_usd"]) == D("0.006") and by["llm-3"]["input_tokens"] is None
    )
    assert "input" not in by["llm-1"]  # lists stay light; text is in the trace detail
    only = (await get(client, env, "spans", trace_id=by["llm-1"]["trace_id"]))["items"]
    assert {i["name"] for i in only} == {"llm-1", "search"}


@pytest.mark.parametrize("sort", ["started_at", "duration_ms", "cost", "name"])
@pytest.mark.parametrize("order", ["asc", "desc"])
async def test_span_pagination(client, env, data, sort, order):
    full = [i["id"] for i in (await get(client, env, "spans", sort=sort, order=order))["items"]]
    seen, cursor = [], None
    for _ in range(10):
        params = {"sort": sort, "order": order, "limit": 2}
        if cursor:
            params["cursor"] = cursor
        page = await get(client, env, "spans", **params)
        seen += [i["id"] for i in page["items"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == full and len(set(seen)) == 5


async def test_span_validation(client, env, data):
    await get(client, env, "spans", expect=422, kind="nope")
    await get(client, env, "spans", expect=400, sort="bogus")
    await get(client, env, "spans", expect=400, cursor="xx")


# -- error log --------------------------------------------------------------------------------


@pytest.fixture
async def errs(client, env):
    t1, t2, t3, t4 = tid(), tid(), tid(), tid()

    def e(msg, typ="TimeoutError"):
        return {"type": typ, "message": msg, "stack_trace": f"Traceback ... {msg}"}

    await ingest(
        client,
        env,
        [tr(t, h, f"e{h}") for t, h in ((t1, 0), (t2, 1), (t3, 2), (t4, 3))],
        [
            sp(t1, 0, name="call-a", kind="api", status="error", error=e("timed out after 5s")),
            sp(t2, 1, name="call-b", kind="api", status="error", error=e("timed out after 30s")),
            sp(
                t2,
                1,
                name="call-c",
                kind="tool",
                status="error",
                ended_at=iso(at(1) + timedelta(milliseconds=90)),
                error=e("timed out after 31s"),
            ),
            sp(t3, 2, name="parse", kind="tool", status="error", error=e("bad json", "ValueError")),
            sp(t4, 3, name="plain", kind="tool", status="error"),  # error without detail
        ],
    )
    return {"t1": t1, "t2": t2, "t3": t3, "t4": t4}


async def test_errors_are_grouped_by_type_and_normalised_message(client, env, errs):
    j = await get(client, env, "errors")
    assert j["total"] == 3
    groups = {g["error_type"]: g for g in j["items"] if g["error_type"] != "Error"}
    to = groups["TimeoutError"]
    assert to["count"] == 3 and to["affected_traces"] == 2  # numbers don't split the group
    assert to["sample_message"] == "timed out after 31s"  # newest occurrence
    assert len(to["sample_trace_ids"]) == 2 and len(set(to["sample_trace_ids"])) == 2
    assert to["first_seen"] <= to["last_seen"] and len(to["fingerprint"]) == 64
    assert groups["ValueError"]["count"] == 1
    assert any(g["error_type"] == "Error" and g["sample_message"] is None for g in j["items"])


async def test_error_samples_are_newest_first_and_capped(client, env):
    traces = [tid() for _ in range(8)]
    await ingest(
        client,
        env,
        [tr(t, h, f"x{h}") for h, t in enumerate(traces)],
        [
            sp(t, h, status="error", error={"type": "Boom", "message": "same"})
            for h, t in enumerate(traces)
        ],
    )
    g = (await get(client, env, "errors"))["items"][0]
    assert g["count"] == 8 and len(g["sample_trace_ids"]) == 5
    ext = {
        i["external_trace_id"]: i["id"]
        for i in (await get(client, env, "traces", limit=20))["items"]
    }
    assert g["sample_trace_ids"] == [ext[t] for t in reversed(traces[-5:])]


@pytest.mark.parametrize(
    "params,expected_types",
    [
        ({"error_type": "ValueError"}, {"ValueError"}),
        ({"q": "TIMED"}, {"TimeoutError"}),
        ({"q": "%"}, set()),
        ({"from": iso(at(2)), "to": iso(at(3))}, {"ValueError"}),
        ({"from": iso(at(3))}, {"Error"}),
    ],
)
async def test_error_filters(client, env, errs, params, expected_types):
    items = (await get(client, env, "errors", **params))["items"]
    assert {g["error_type"] for g in items} == expected_types


async def test_error_sorting_and_paging(client, env, errs):
    by_count = [g["count"] for g in (await get(client, env, "errors", sort="count"))["items"]]
    assert by_count == sorted(by_count, reverse=True) and by_count[0] == 3
    asc = [
        g["count"] for g in (await get(client, env, "errors", sort="count", order="asc"))["items"]
    ]
    assert asc == sorted(asc)
    seen = []
    for off in (0, 1, 2):
        page = await get(client, env, "errors", limit=1, offset=off)
        assert page["total"] == 3
        seen += [g["fingerprint"] for g in page["items"]]
    assert len(set(seen)) == 3
    last = (await get(client, env, "errors", sort="last_seen"))["items"]
    assert [g["last_seen"] for g in last] == sorted((g["last_seen"] for g in last), reverse=True)
    await get(client, env, "errors", expect=400, sort="bogus")
    await get(client, env, "errors", expect=422, limit=0)


async def test_error_occurrences_drill_down(client, env, errs):
    group = next(
        g for g in (await get(client, env, "errors"))["items"] if g["error_type"] == "TimeoutError"
    )
    j = await get(client, env, f"errors/{group['fingerprint']}")
    assert j["total"] == 3
    names_ = {o["span_name"] for o in j["items"]}
    assert names_ == {"call-a", "call-b", "call-c"}
    o = next(o for o in j["items"] if o["span_name"] == "call-a")
    assert o["span_kind"] == "api" and o["stack_trace"].startswith("Traceback") and o["trace_id"]
    assert o["message"] == "timed out after 5s"
    page = await get(client, env, f"errors/{group['fingerprint']}", limit=2, offset=2)
    assert len(page["items"]) == 1
    await get(client, env, f"errors/{'0' * 64}", expect=404)
    await get(client, env, "errors/not-a-fingerprint", expect=404)


# -- isolation and auth -------------------------------------------------------------------------


async def test_every_query_endpoint_requires_auth_and_hides_other_users_data(
    client, env, data, errs, bob
):
    bh, _ = bob
    fp = (await get(client, env, "errors"))["items"][0]["fingerprint"]
    paths = ["traces", "spans", "errors", f"errors/{fp}"]
    for path in paths:
        url = f"{P}/{env['pid']}/{path}"
        assert (await client.get(url)).status_code == 401, path
        assert (await client.get(url, headers=bh)).status_code == 404, path
    # Bob's own project is empty and never shows Alice's rows, even for the same fingerprint
    other = (await client.post(P, json={"name": "bobs"}, headers=bh)).json()["id"]
    for path in ("traces", "spans", "errors"):
        j = (await client.get(f"{P}/{other}/{path}", headers=bh)).json()
        assert j["items"] == [], path
    assert (await client.get(f"{P}/{other}/errors/{fp}", headers=bh)).status_code == 404


async def test_project_scoping_with_same_external_ids(client, env, bob):
    bh, _ = bob
    other = (await client.post(P, json={"name": "bobs"}, headers=bh)).json()["id"]
    key = (await client.post(f"{P}/{other}/api-keys", json={"name": "k"}, headers=bh)).json()
    t = tid()
    await ingest(client, env, [tr(t, 0, "mine")])
    r = await client.post(
        URL,
        json={"traces": [tr(t, 0, "theirs")]},
        headers={"X-AgentWatch-Key": key.get("key") or key["raw_key"]},
    )
    assert r.status_code == 202
    assert [i["name"] for i in (await get(client, env, "traces"))["items"]] == ["mine"]
    theirs = (await client.get(f"{P}/{other}/traces", headers=bh)).json()["items"]
    assert [i["name"] for i in theirs] == ["theirs"]


# -- compatibility with metrics / efficiency ------------------------------------------------------


async def test_list_totals_agree_with_metrics_summary(client, env, data):
    items = (await get(client, env, "traces"))["items"]
    window = {"from": iso(at(-1)), "to": iso(at(10))}
    s = (
        await client.get(f"{P}/{env['pid']}/metrics/summary", params=window, headers=env["h"])
    ).json()
    assert s["tokens"]["input_tokens"] == sum(i["total_input_tokens"] or 0 for i in items)
    assert s["tokens"]["output_tokens"] == sum(i["total_output_tokens"] or 0 for i in items)
    assert D(s["cost"]["estimated_cost_usd"]) == sum(
        (D(i["total_estimated_cost_usd"]) for i in items if i["total_estimated_cost_usd"]), D(0)
    )
    slow = (
        await client.get(f"{P}/{env['pid']}/metrics/slowest", params=window, headers=env["h"])
    ).json()
    assert slow["items"][0]["name"] == "beta-sales"  # same answer as sort=duration_ms desc
    top = (await get(client, env, "traces", sort="duration_ms", limit=1))["items"][0]
    assert top["name"] == slow["items"][0]["name"]


async def test_query_count_does_not_grow_with_page_size(client, engine, env):
    statements: list[str] = []

    def count(conn, cursor, statement, *a):  # noqa: ANN001
        statements.append(statement)

    event.listen(engine.sync_engine, "before_cursor_execute", count)
    try:
        counts = []
        for n in (3, 12):
            ts = [tid() for _ in range(n)]
            await ingest(
                client,
                env,
                [tr(t, i, f"n{n}-{i}") for i, t in enumerate(ts)],
                [sp(t, i) for i, t in enumerate(ts)],
            )
            statements.clear()
            j = await get(client, env, "traces", limit=100, include_total=True)
            counts.append(len(statements))
            assert len(j["items"]) >= n
    finally:
        event.remove(engine.sync_engine, "before_cursor_execute", count)
    assert counts[0] == counts[1] <= 8  # no per-row (N+1) queries


async def test_planner_can_use_the_new_indexes(db, client, env, data):
    await db.execute(text("SET enable_seqscan = off"))
    pid = env["pid"]
    checks = {
        f"SELECT id FROM traces WHERE project_id = '{pid}' ORDER BY started_at DESC LIMIT 10": "ix_traces_",
        f"SELECT id FROM traces WHERE project_id = '{pid}' ORDER BY duration_ms DESC LIMIT 10": "ix_traces_",
        f"SELECT id FROM spans WHERE project_id = '{pid}' AND model = 'm1'": "ix_spans_",
        f"SELECT id FROM spans WHERE project_id = '{pid}' AND kind = 'llm' ORDER BY started_at DESC": "ix_spans_",
        f"SELECT id FROM errors WHERE project_id = '{pid}' AND fingerprint = 'x'": "ix_errors_",
        'SELECT id FROM traces WHERE attributes @> \'{"env": "prod"}\'': "ix_traces_",
    }
    for sql, needle in checks.items():
        plan = "\n".join(r[0] for r in await db.execute(text("EXPLAIN " + sql)))
        assert needle in plan, (sql, plan)
