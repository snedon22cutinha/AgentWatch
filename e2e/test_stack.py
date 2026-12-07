"""End to end against a running Compose stack: SDK -> API -> database -> analytics -> worker.

Run it with ``e2e/run.sh``, which starts a throwaway stack and removes it afterwards. Skipped
when ``E2E_API_URL`` is not set.
"""

from __future__ import annotations

import os
import secrets
import shlex
import subprocess
import sys
import time
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from agentwatch import AgentWatch

API_URL = os.environ.get("E2E_API_URL", "")
DASHBOARD_URL = os.environ.get("E2E_DASHBOARD_URL", "")
COMPOSE = shlex.split(os.environ.get("E2E_COMPOSE", ""))

pytestmark = pytest.mark.skipif(not API_URL, reason="E2E_API_URL not set; use e2e/run.sh")


def wait_for(check: Callable[[], bool], what: str, timeout: float) -> None:
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, f"timed out waiting for {what}"
        time.sleep(1)


def compose(*args: str) -> str:
    done = subprocess.run([*COMPOSE, *args], capture_output=True, text=True, check=True)
    return done.stdout + done.stderr


@pytest.fixture(scope="module")
def api() -> Iterator[httpx.Client]:
    with httpx.Client(base_url=f"{API_URL}/api/v1", trust_env=False, timeout=10) as client:
        credentials = {"email": "e2e@example.com", "password": secrets.token_urlsafe(16)}
        assert client.post("/auth/register", json=credentials).status_code == 201
        token = client.post("/auth/login", json=credentials).json()["access_token"]
        client.headers["Authorization"] = f"Bearer {token}"
        yield client


@pytest.fixture(scope="module")
def project(api: httpx.Client) -> dict[str, str]:
    project_id = api.post("/projects", json={"name": "e2e"}).json()["id"]
    price = {
        "provider": "e2e",
        "model": "e2e-model",
        "input_price_per_mtok": "1.00",
        "output_price_per_mtok": "2.00",
    }
    assert api.post(f"/projects/{project_id}/pricing", json=price).status_code == 201
    key = api.post(f"/projects/{project_id}/api-keys", json={"name": "e2e"}).json()["key"]
    return {"id": project_id, "key": key}


@pytest.fixture(scope="module")
def sent(project: dict[str, str]) -> None:
    """Three traces through the real SDK: two succeed, one raises."""
    watch = AgentWatch(api_key=project["key"], endpoint=API_URL)
    with watch:
        for index in range(3):
            try:
                with watch.trace("e2e-agent") as trace:
                    with trace.span("search", kind="tool"):
                        pass
                    with trace.span("answer", kind="llm") as span:
                        span.set_llm(
                            provider="e2e",
                            model="e2e-model",
                            input_tokens=1000,
                            output_tokens=500,
                        )
                    if index == 2:
                        raise ValueError("e2e failure")
            except ValueError:
                pass
        watch.flush()
    stats = watch.stats()
    assert (stats["sent_traces"], stats["sent_spans"], stats["lost_items"]) == (3, 6, 0)


def test_traces_are_returned(api: httpx.Client, project: dict[str, str], sent: None) -> None:
    items = api.get(f"/projects/{project['id']}/traces").json()["items"]
    assert sorted(t["status"] for t in items) == ["error", "success", "success"]
    detail = api.get(f"/traces/{items[0]['id']}").json()
    assert sorted(s["name"] for s in detail["spans"]) == ["answer", "search"]


def test_analytics_reflect_them(api: httpx.Client, project: dict[str, str], sent: None) -> None:
    summary = api.get(f"/projects/{project['id']}/metrics/summary").json()
    assert summary["tokens"]["input_tokens"] == 3000
    assert summary["tokens"]["output_tokens"] == 1500
    # 3 x (1000 x $1 + 500 x $2) per million tokens
    assert Decimal(str(summary["cost"]["estimated_cost_usd"])) == Decimal("0.006")
    overview = api.get(f"/projects/{project['id']}/analytics/summary").json()
    assert overview["traces"]["total"] == 3
    assert overview["traces"]["error"] == 1
    errors = api.get(f"/projects/{project['id']}/errors").json()["items"]
    assert [e["error_type"] for e in errors] == ["ValueError"]


def test_dashboard_is_served_and_may_call_the_api() -> None:
    page = httpx.get(f"{DASHBOARD_URL}/traces", trust_env=False)  # client-side route
    assert page.status_code == 200 and '<div id="root">' in page.text
    assert f"connect-src 'self' {API_URL}" in page.headers["content-security-policy"]
    preflight = httpx.options(
        f"{API_URL}/api/v1/projects",
        headers={"Origin": DASHBOARD_URL, "Access-Control-Request-Method": "GET"},
        trust_env=False,
    )
    assert preflight.headers.get("access-control-allow-origin") == DASHBOARD_URL


def test_worker_applies_retention(api: httpx.Client, project: dict[str, str], sent: None) -> None:
    old = (datetime.now(UTC) - timedelta(days=3)).isoformat()
    trace = {"trace_id": "old", "name": "old-run", "status": "success", "started_at": old}
    response = api.post(
        "/ingest/batch", json={"traces": [trace]}, headers={"X-AgentWatch-Key": project["key"]}
    )
    assert response.json()["accepted_traces"] == 1

    def names() -> list[str]:
        params = {"started_after": (datetime.now(UTC) - timedelta(days=30)).isoformat()}
        listing = api.get(f"/projects/{project['id']}/traces", params=params).json()
        return [t["name"] for t in listing["items"]]

    assert "old-run" in names()
    assert api.patch(f"/projects/{project['id']}", json={"retention_days": 1}).status_code == 200
    compose("exec", "-T", "worker", "celery", "-A", "app.workers.celery_app", "call",
            "agentwatch.apply_retention")  # fmt: skip
    wait_for(lambda: "old-run" not in names(), "the worker to delete the old trace", 30)
    assert names().count("e2e-agent") == 3


def test_beat_schedules_work_that_the_worker_runs() -> None:
    task = "agentwatch.dispatch_pending_evaluations"  # every 60 s
    wait_for(
        lambda: any(
            task in line and "succeeded" in line for line in compose("logs", "worker").splitlines()
        ),
        "a scheduled task to succeed",
        100,
    )
    assert "Sending due task dispatch-pending-evaluations" in compose("logs", "beat")


def test_demo_script_creates_a_labelled_project() -> None:
    email, password = "e2e-demo@example.com", secrets.token_urlsafe(16)
    script = Path(__file__).resolve().parents[1] / "scripts" / "seed_demo_data.py"
    env = {**os.environ, "AGENTWATCH_DEMO_EMAIL": email, "AGENTWATCH_DEMO_PASSWORD": password}
    command = [sys.executable, str(script), "--api-url", API_URL, "--traces", "8"]
    refused = subprocess.run(command, env=env, capture_output=True, text=True)
    assert refused.returncode != 0 and "--create-demo-data" in refused.stderr
    subprocess.run([*command, "--create-demo-data"], env=env, check=True)

    with httpx.Client(base_url=f"{API_URL}/api/v1", trust_env=False) as client:
        login = client.post("/auth/login", json={"email": email, "password": password})
        client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
        [demo] = client.get("/projects").json()["items"]
        assert demo["is_demo"] and demo["name"].startswith("[DEMO]")
        assert len(client.get(f"/projects/{demo['id']}/traces").json()["items"]) == 8
