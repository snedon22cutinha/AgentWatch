"""The real SDK -> real HTTP -> real uvicorn process -> real PostgreSQL.

Only the LLM responses are fakes (plain objects shaped like provider responses).
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from decimal import Decimal as D
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import select

from app.models import CostStatus, ErrorRecord, Span, Trace

SDK_DIR = Path(__file__).resolve().parents[3] / "sdk"
if not (SDK_DIR / "agentwatch").is_dir():  # pragma: no cover
    pytest.skip("sdk/ not found", allow_module_level=True)
sys.path.insert(0, str(SDK_DIR))
from agentwatch import AgentWatch  # noqa: E402

BACKEND_DIR = Path(__file__).resolve().parents[2]
P = "/api/v1/projects"


@pytest.fixture
def server(_database):  # type: ignore[no-untyped-def]
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "app.main:app",
            "--port",
            str(port),
            "--log-level",
            "warning",
        ],
        cwd=BACKEND_DIR,
        env=os.environ.copy(),
    )
    url = f"http://127.0.0.1:{port}"
    try:
        for _ in range(100):
            try:
                if httpx.get(f"{url}/api/v1/health", timeout=0.5).status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        else:
            raise RuntimeError("uvicorn did not start")
        yield url
    finally:
        proc.terminate()
        proc.wait(timeout=10)


async def test_sdk_traces_land_in_the_database_with_correct_numbers(server, client, db, alice):
    h, _ = alice
    pid = (await client.post(P, json={"name": "e2e"}, headers=h)).json()["id"]
    key = (await client.post(f"{P}/{pid}/api-keys", json={"name": "k"}, headers=h)).json()
    raw = key.get("key") or key["raw_key"]
    await client.post(
        f"{P}/{pid}/pricing",
        headers=h,
        json={
            "provider": "openai",
            "model": "gpt-test",
            "input_price_per_mtok": "2",
            "output_price_per_mtok": "8",
            "effective_from": "2020-01-01T00:00:00Z",
        },
    )

    openai_response = SimpleNamespace(
        model="gpt-test",
        usage=SimpleNamespace(
            prompt_tokens=1000,
            completion_tokens=500,
            total_tokens=1500,
            prompt_tokens_details=SimpleNamespace(cached_tokens=0),
            completion_tokens_details=SimpleNamespace(reasoning_tokens=40),
        ),
    )
    no_usage_response = SimpleNamespace(model="gpt-test", usage=None)

    watch = AgentWatch(api_key=raw, endpoint=server, flush_interval=0.05, timeout=5)
    with watch.trace("support", agent_name="support-bot", user_id="u1") as tr:
        with tr.span("search", kind="tool") as s:
            time.sleep(0.02)
            s.set_output("docs")
        with tr.span("answer", kind="llm") as s:
            s.record_usage(openai_response, provider="openai")
        with tr.span("gemini-answer", kind="llm") as s:
            s.record_usage(
                {
                    "modelVersion": "gemini-test",
                    "usageMetadata": {
                        "promptTokenCount": 200,
                        "candidatesTokenCount": 30,
                        "thoughtsTokenCount": 20,
                        "totalTokenCount": 250,
                        "cachedContentTokenCount": 50,
                    },
                },
                provider="gemini",
            )
        with tr.span("answer-no-usage", kind="llm") as s:
            s.set_llm(provider="openai", model="gpt-test")
            s.record_usage(no_usage_response, provider="openai")
        try:
            with tr.span("crm", kind="api"):
                raise ConnectionError("crm down")
        except ConnectionError:
            pass
    assert watch.flush(10)
    assert watch.stats()["failed_batches"] == 0
    watch.shutdown()

    trace = (await db.scalars(select(Trace))).one()
    assert trace.name == "support" and trace.status.value == "success"
    assert trace.duration_ms is not None and trace.duration_ms >= 20
    spans = {s.name: s for s in await db.scalars(select(Span))}
    assert set(spans) == {"search", "answer", "gemini-answer", "answer-no-usage", "crm"}
    g = spans["gemini-answer"]  # Gemini: output = candidates + thoughts; usage kept separately
    assert (g.input_tokens, g.output_tokens, g.total_tokens) == (200, 50, 250)
    assert (g.cached_input_tokens, g.reasoning_tokens, g.usage_source) == (50, 20, "gemini")
    assert g.cost_status == CostStatus.NO_PRICING and g.estimated_cost_usd is None
    llm = spans["answer"]
    assert (llm.input_tokens, llm.output_tokens, llm.total_tokens, llm.reasoning_tokens) == (
        1000,
        500,
        1500,
        40,
    )
    assert llm.estimated_cost_usd == D("0.006") and llm.cost_status == CostStatus.ESTIMATED
    assert llm.usage_source == "openai" and llm.usage_raw["prompt_tokens"] == 1000
    nu = spans["answer-no-usage"]
    assert nu.input_tokens is None and nu.estimated_cost_usd is None
    assert nu.cost_status == CostStatus.NO_USAGE
    assert spans["crm"].status.value == "error"
    assert (await db.scalars(select(ErrorRecord))).one().error_type == "ConnectionError"
    assert trace.total_input_tokens == 1200 and trace.total_estimated_cost_usd == D("0.006")
    assert trace.error_count == 1
    # every span belongs to the trace
    assert all(s.trace_id == trace.id for s in spans.values())

    summary = (await client.get(f"{P}/{pid}/metrics/summary", headers=h)).json()
    assert summary["tokens"]["input_tokens"] == 1200
    assert D(summary["cost"]["estimated_cost_usd"]) == D("0.006")
    assert summary["cost"]["no_usage_spans"] == 1 and summary["cost"]["no_pricing_spans"] == 1
