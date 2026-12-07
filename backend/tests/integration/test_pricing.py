"""Pricing API, versioned resolution, span costing and recalculation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from decimal import Decimal as D

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from app.models import CostStatus, ModelPricing, Span, SpanKind, SpanStatus, Trace, TraceStatus
from app.schemas.pricing import PricingCreate
from app.services.cost import price_span, recompute_trace_totals
from app.services.pricing import create_pricing, resolve_pricing

P = "/api/v1/projects"
T0 = datetime(2026, 1, 1, tzinfo=UTC)


async def project(client, headers, name="proj") -> str:
    return (await client.post(P, json={"name": name}, headers=headers)).json()["id"]


def body(**kw):
    base = {
        "provider": "OpenAI",
        "model": "Test-Model",
        "input_price_per_mtok": "2.00",
        "output_price_per_mtok": "8.00",
        "effective_from": T0.isoformat(),
    }
    base.update(kw)
    return base


async def seed_span(
    db,
    pid,
    *,
    model="test-model",
    provider="openai",
    inp=1000,
    out=500,
    cached=None,
    at=None,
    kind=SpanKind.LLM,
    trace=None,
):
    at = at or T0 + timedelta(days=1)
    if trace is None:
        trace = Trace(
            project_id=uuid.UUID(pid),
            external_trace_id=uuid.uuid4().hex,
            name="t",
            status=TraceStatus.SUCCESS,
            started_at=at,
            duration_ms=10.0,
        )
        db.add(trace)
        await db.flush()
    span = Span(
        trace_id=trace.id,
        project_id=uuid.UUID(pid),
        external_span_id=uuid.uuid4().hex,
        name="s",
        kind=kind,
        status=SpanStatus.OK,
        started_at=at,
        duration_ms=5.0,
        provider=provider,
        model=model,
        input_tokens=inp,
        output_tokens=out,
        cached_input_tokens=cached,
    )
    db.add(span)
    await db.commit()
    return span


# -- API ------------------------------------------------------------------------------------


async def test_create_normalizes_and_exposes_per_token_price(client, alice):
    h, _ = alice
    pid = await project(client, h)
    r = await client.post(f"{P}/{pid}/pricing", json=body(), headers=h)
    assert r.status_code == 201, r.text
    j = r.json()
    assert (j["provider"], j["model"], j["version"], j["scope"]) == (
        "openai",
        "test-model",
        1,
        "project",
    )
    assert D(j["input_price_per_token"]) == D("0.000002")
    assert D(j["output_price_per_token"]) == D("0.000008")


@pytest.mark.parametrize(
    "patch",
    [
        {"input_price_per_mtok": "-1"},
        {"output_price_per_mtok": "abc"},
        {"provider": ""},
        {"effective_from": "2026-01-01T00:00:00"},  # naive datetime
    ],
)
async def test_create_validation(client, alice, patch):
    h, _ = alice
    pid = await project(client, h)
    r = await client.post(f"{P}/{pid}/pricing", json=body(**patch), headers=h)
    assert r.status_code == 422


async def test_new_version_closes_previous_and_history_is_append_only(client, alice):
    h, _ = alice
    pid = await project(client, h)
    first = (await client.post(f"{P}/{pid}/pricing", json=body(), headers=h)).json()
    later = (T0 + timedelta(days=10)).isoformat()
    second = await client.post(
        f"{P}/{pid}/pricing", json=body(input_price_per_mtok="1", effective_from=later), headers=h
    )
    assert second.status_code == 201 and second.json()["version"] == 2
    got = (await client.get(f"{P}/{pid}/pricing/{first['id']}", headers=h)).json()
    assert datetime.fromisoformat(got["effective_to"]) == datetime.fromisoformat(later)
    # not later than the latest entry -> rejected
    dup = await client.post(f"{P}/{pid}/pricing", json=body(effective_from=later), headers=h)
    assert dup.status_code == 409


async def test_patch_retires_but_cannot_change_prices(client, alice):
    h, _ = alice
    pid = await project(client, h)
    e = (await client.post(f"{P}/{pid}/pricing", json=body(), headers=h)).json()
    url = f"{P}/{pid}/pricing/{e['id']}"
    end = (T0 + timedelta(days=5)).isoformat()
    ok = await client.patch(url, json={"effective_to": end, "source_note": "checked"}, headers=h)
    assert ok.status_code == 200 and ok.json()["source_note"] == "checked"
    assert D(ok.json()["input_price_per_mtok"]) == D(e["input_price_per_mtok"])
    assert (await client.patch(url, json={"effective_to": None}, headers=h)).status_code == 400
    before = (T0 - timedelta(days=1)).isoformat()
    assert (await client.patch(url, json={"effective_to": before}, headers=h)).status_code == 400


async def test_global_prices_visible_but_read_only(client, db, alice):
    h, _ = alice
    pid = await project(client, h)
    g = await create_pricing(db, None, PricingCreate.model_validate(body(model="global-model")))
    listing = (await client.get(f"{P}/{pid}/pricing", headers=h)).json()
    assert [i["scope"] for i in listing["items"]] == ["global"]
    r = await client.patch(f"{P}/{pid}/pricing/{g.id}", json={"source_note": "x"}, headers=h)
    assert r.status_code == 403


async def test_pricing_isolated_between_users(client, alice, bob):
    ah, _ = alice
    bh, _ = bob
    pid = await project(client, ah)
    e = (await client.post(f"{P}/{pid}/pricing", json=body(), headers=ah)).json()
    for method, url, payload in [
        ("GET", f"{P}/{pid}/pricing", None),
        ("POST", f"{P}/{pid}/pricing", body()),
        ("GET", f"{P}/{pid}/pricing/{e['id']}", None),
        ("PATCH", f"{P}/{pid}/pricing/{e['id']}", {"source_note": "x"}),
        ("POST", f"{P}/{pid}/pricing/recalculate", {}),
    ]:
        r = await client.request(method, url, json=payload, headers=bh)
        assert r.status_code == 404, (method, url)
    other = await project(client, bh, "bobs")
    assert (await client.get(f"{P}/{other}/pricing", headers=bh)).json()["total"] == 0


async def test_pricing_requires_auth(client):
    assert (await client.get(f"{P}/{uuid.uuid4()}/pricing")).status_code == 401


# -- resolution -----------------------------------------------------------------------------


async def test_resolution_by_time_project_override_and_prefix(client, db, alice):
    h, _ = alice
    pid = uuid.UUID(await project(client, h))
    await create_pricing(
        db,
        None,
        PricingCreate.model_validate(body(input_price_per_mtok="1", effective_from=T0.isoformat())),
    )
    await create_pricing(
        db,
        None,
        PricingCreate.model_validate(
            body(input_price_per_mtok="5", effective_from=(T0 + timedelta(days=10)).isoformat())
        ),
    )
    early = await resolve_pricing(db, pid, "OPENAI", "test-model", T0 + timedelta(days=1))
    late = await resolve_pricing(db, pid, "openai", "models/test-model", T0 + timedelta(days=11))
    assert (early.version, late.version) == (1, 2)
    assert await resolve_pricing(db, pid, "openai", "test-model", T0 - timedelta(days=1)) is None
    assert await resolve_pricing(db, pid, "other", "test-model", T0 + timedelta(days=1)) is None

    # project override beats global
    await create_pricing(
        db,
        pid,
        PricingCreate.model_validate(body(input_price_per_mtok="9", effective_from=T0.isoformat())),
    )
    got = await resolve_pricing(db, pid, "openai", "test-model", T0 + timedelta(days=11))
    assert got.project_id == pid and got.input_price_per_mtok == D("9")

    # prefix matching is opt-in only
    assert (
        await resolve_pricing(db, pid, "openai", "test-model-2026", T0 + timedelta(days=1)) is None
    )
    await create_pricing(
        db, pid, PricingCreate.model_validate(body(match_prefix=True, input_price_per_mtok="7"))
    )
    pre = await resolve_pricing(db, pid, "openai", "test-model-2026", T0 + timedelta(days=1))
    assert pre.match_prefix and pre.input_price_per_mtok == D("7")
    exact = await resolve_pricing(db, pid, "openai", "test-model", T0 + timedelta(days=1))
    assert not exact.match_prefix  # exact beats prefix


async def test_db_constraints(client, db, alice):
    h, _ = alice
    pid = uuid.UUID(await project(client, h))
    db.add(
        ModelPricing(
            project_id=pid,
            provider="x",
            model="m",
            input_price_per_mtok=D(-1),
            output_price_per_mtok=D(1),
            effective_from=T0,
        )
    )
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
    e = ModelPricing(
        project_id=pid,
        provider="x",
        model="m",
        input_price_per_mtok=D(1),
        output_price_per_mtok=D(1),
        effective_from=T0,
        effective_to=T0,
    )
    db.add(e)
    with pytest.raises(IntegrityError):  # effective_to must be after effective_from
        await db.commit()


# -- span costing ---------------------------------------------------------------------------


async def test_price_span_exact_cost_and_version_snapshot(client, db, alice):
    h, _ = alice
    pid = await project(client, h)
    await client.post(f"{P}/{pid}/pricing", json=body(), headers=h)
    span = await seed_span(db, pid)
    assert await price_span(db, span) == CostStatus.ESTIMATED
    assert span.estimated_cost_usd == D("0.006")  # 1000x2/1M + 500x8/1M
    assert span.pricing_version == 1 and span.pricing_id is not None
    snap = span.cost_details["pricing"]
    assert snap["input_price_per_mtok"] == "2.00000000" and snap["scope"] == "project"
    assert span.reported_cost_usd is None  # estimate never written into the "actual" field


async def test_price_span_keeps_reported_cost_separate(client, db, alice):
    h, _ = alice
    pid = await project(client, h)
    await client.post(f"{P}/{pid}/pricing", json=body(), headers=h)
    span = await seed_span(db, pid)
    span.reported_cost_usd = D("0.123")
    await price_span(db, span)
    assert span.reported_cost_usd == D("0.123")
    assert span.estimated_cost_usd == D("0.006")


async def test_unknown_stays_null(client, db, alice):
    h, _ = alice
    pid = await project(client, h)
    no_price = await seed_span(db, pid, model="unpriced")
    no_usage = await seed_span(db, pid, inp=None, out=None)
    half = await seed_span(db, pid, inp=10, out=None)
    tool = await seed_span(
        db, pid, kind=SpanKind.TOOL, model=None, provider=None, inp=None, out=None
    )
    assert await price_span(db, no_price) == CostStatus.NO_PRICING
    assert await price_span(db, no_usage) == CostStatus.NO_USAGE
    assert await price_span(db, half) == CostStatus.NO_USAGE
    assert await price_span(db, tool) is None
    for s in (no_price, no_usage, half, tool):
        assert s.estimated_cost_usd is None  # never 0


async def test_old_spans_keep_the_price_that_applied(client, db, alice):
    h, _ = alice
    pid = await project(client, h)
    await client.post(f"{P}/{pid}/pricing", json=body(), headers=h)
    await client.post(
        f"{P}/{pid}/pricing",
        json=body(input_price_per_mtok="4", effective_from=(T0 + timedelta(days=10)).isoformat()),
        headers=h,
    )
    old = await seed_span(db, pid, at=T0 + timedelta(days=1))
    new = await seed_span(db, pid, at=T0 + timedelta(days=11))
    await price_span(db, old)
    await price_span(db, new)
    assert (old.pricing_version, new.pricing_version) == (1, 2)
    assert old.estimated_cost_usd == D("0.006")
    assert new.estimated_cost_usd == D("0.008")  # 1000x4/1M + 0.004


async def test_recalculate_after_adding_price_is_idempotent(client, db, alice):
    h, _ = alice
    pid = await project(client, h)
    s1 = await seed_span(db, pid)
    s2 = await seed_span(db, pid, inp=None, out=None)
    r = await client.post(f"{P}/{pid}/pricing/recalculate", json={}, headers=h)
    assert r.json() == {"examined": 2, "estimated": 0, "no_usage": 1, "no_pricing": 1, "changed": 2}
    await client.post(f"{P}/{pid}/pricing", json=body(), headers=h)
    r = (await client.post(f"{P}/{pid}/pricing/recalculate", headers=h)).json()
    assert r["estimated"] == 1 and r["no_usage"] == 1 and r["changed"] == 1
    again = (await client.post(f"{P}/{pid}/pricing/recalculate", headers=h)).json()
    assert again["changed"] == 0 and again["examined"] == 1  # only the no-usage span remains
    await db.refresh(s1)
    await db.refresh(s2)
    assert s1.estimated_cost_usd == D("0.006") and s2.estimated_cost_usd is None
    trace = await db.get(Trace, s1.trace_id)
    await db.refresh(trace)
    assert trace.total_estimated_cost_usd == D("0.006")
    assert trace.total_input_tokens == 1000 and trace.total_output_tokens == 500


async def test_trace_totals_null_when_nothing_known(client, db, alice):
    h, _ = alice
    pid = await project(client, h)
    s = await seed_span(db, pid, inp=None, out=None)
    await recompute_trace_totals(db, [s.trace_id])
    await db.commit()
    t = await db.get(Trace, s.trace_id)
    await db.refresh(t)
    assert t.total_input_tokens is None and t.total_estimated_cost_usd is None


async def test_span_db_constraints(client, db, alice):
    h, _ = alice
    pid = await project(client, h)
    s = await seed_span(db, pid)
    s.input_tokens = -1
    with pytest.raises(IntegrityError):
        await db.commit()
    await db.rollback()
    s = (await db.scalars(select(Span))).first()
    s.estimated_cost_usd = D(-1)
    with pytest.raises(IntegrityError):
        await db.commit()
