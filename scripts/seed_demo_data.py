#!/usr/bin/env python3
"""DEMO DATA ONLY: fill a ``[DEMO]`` project by running a pretend agent through the real SDK.

Nothing is inserted into the database directly. Traces go through ``POST /ingest/batch``, so every
number the dashboard shows is computed from ingested data. The agent, its models, token counts and
prices are INVENTED (provider ``demo``). No quality scores are created.

It never runs on its own: you must pass ``--create-demo-data``.

    export AGENTWATCH_DEMO_EMAIL=you@example.com
    export AGENTWATCH_DEMO_PASSWORD=...        # or leave unset to be prompted
    sdk/.venv/bin/python scripts/seed_demo_data.py --create-demo-data

The account is created if it does not exist. Delete the project in Settings to remove the data.
Needs the SDK installed (``pip install -e sdk``).
"""

from __future__ import annotations

import argparse
import getpass
import os
import random
import sys
import time
from typing import Any
from urllib.parse import urlsplit

import httpx

from agentwatch import AgentWatch

PROJECT_NAME = "[DEMO] Support agent"
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
QUESTIONS = (
    "What is your refund policy?",
    "How long does shipping take?",
    "Can I change my delivery address?",
    "Do you sell gift cards?",
)
# Only "demo-small" gets a price, so the dashboard also shows how an unknown cost looks.
PRICED_MODEL = "demo-small"
UNPRICED_MODEL = "demo-large"


class SeedError(RuntimeError):
    pass


def _check(response: httpx.Response) -> Any:
    if response.is_error:
        raise SeedError(
            f"{response.request.method} {response.request.url.path} failed "
            f"({response.status_code}): {response.text[:300]}"
        )
    return response.json()


def sign_in(api: httpx.Client, email: str, password: str) -> dict[str, str]:
    credentials = {"email": email, "password": password}
    created = api.post("/auth/register", json=credentials)
    if created.status_code not in (201, 409):  # 409: the account already exists
        _check(created)
    token = _check(api.post("/auth/login", json=credentials))["access_token"]
    return {"Authorization": f"Bearer {token}"}


def demo_project(api: httpx.Client, auth: dict[str, str]) -> str:
    listing = _check(api.get("/projects", params={"limit": 100}, headers=auth))
    for project in listing["items"]:
        if project["name"] == PROJECT_NAME and project["role"] == "owner":
            if not project["is_demo"]:
                raise SeedError(f"{PROJECT_NAME!r} exists but is not a demo project; rename it")
            return str(project["id"])
    body = {"name": PROJECT_NAME, "description": "Generated sample data", "is_demo": True}
    project_id = str(_check(api.post("/projects", json=body, headers=auth))["id"])
    price = {
        "provider": "demo",
        "model": PRICED_MODEL,
        "input_price_per_mtok": "1.00",
        "output_price_per_mtok": "2.00",
        "source_note": "[DEMO] invented price for sample data",
    }
    _check(api.post(f"/projects/{project_id}/pricing", json=price, headers=auth))
    return project_id


def run_agent(watch: AgentWatch, rng: random.Random, index: int) -> None:
    question = rng.choice(QUESTIONS)
    with watch.trace("demo-support-agent", agent_name="demo-support-agent") as trace:
        trace.set_input(question)
        try:
            with trace.span("knowledge-search", kind="tool") as span:
                span.set_input(question)
                time.sleep(rng.uniform(0.005, 0.03))
                if "gift cards" in question:
                    raise LookupError("no article found")
                span.set_output("Found one help article.")
        except LookupError:
            pass  # handled: the span failed, the run goes on
        model = UNPRICED_MODEL if index % 4 == 0 else PRICED_MODEL
        with trace.span("answer", kind="llm") as span:
            span.set_input(question)
            time.sleep(rng.uniform(0.01, 0.06))
            span.set_llm(
                provider="demo",
                model=model,
                input_tokens=rng.randint(80, 400),
                output_tokens=rng.randint(20, 150),
            )
            span.set_output("[DEMO] stub answer")
        if index % 7 == 6:
            raise TimeoutError("[DEMO] order service timed out")
        trace.set_output("[DEMO] stub answer")


def seed(api_url: str, email: str, password: str, count: int) -> str:
    rng = random.Random()
    with httpx.Client(base_url=f"{api_url}/api/v1", trust_env=False, timeout=10) as api:
        auth = sign_in(api, email, password)
        project_id = demo_project(api, auth)
        keys = f"/projects/{project_id}/api-keys"
        key = _check(api.post(keys, json={"name": "demo seed"}, headers=auth))
        try:
            watch = AgentWatch(api_key=key["key"], endpoint=api_url, environment="demo")
            with watch:
                for index in range(count):
                    try:
                        run_agent(watch, rng, index)
                    except TimeoutError:
                        pass  # recorded on the trace
                watch.flush()
            stats = watch.stats()
            if stats["sent_traces"] != count:
                raise SeedError(f"only {stats['sent_traces']} of {count} traces were delivered")
        finally:
            api.post(f"{keys}/{key['id']}/revoke", headers=auth)  # the key was single-use
    return project_id


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create DEMO data in a [DEMO] project.")
    parser.add_argument("--create-demo-data", action="store_true", help="required: opt in")
    parser.add_argument("--api-url", default=os.environ.get("AGENTWATCH_ENDPOINT"))
    parser.add_argument("--traces", type=int, default=40, help="1-500 (default 40)")
    parser.add_argument("--allow-remote", action="store_true", help="permit a non-local API")
    args = parser.parse_args(argv)
    api_url = (args.api_url or "http://localhost:8000").rstrip("/")

    if not args.create_demo_data:
        parser.error("this creates sample data; pass --create-demo-data to confirm")
    if not 1 <= args.traces <= 500:
        parser.error("--traces must be between 1 and 500")
    if os.environ.get("ENVIRONMENT") == "production":
        parser.error("refusing to create demo data with ENVIRONMENT=production")
    if urlsplit(api_url).hostname not in LOCAL_HOSTS and not args.allow_remote:
        parser.error(f"{api_url} is not local; pass --allow-remote if you really mean it")

    email = os.environ.get("AGENTWATCH_DEMO_EMAIL") or input("Dashboard account email: ")
    password = os.environ.get("AGENTWATCH_DEMO_PASSWORD") or getpass.getpass("Password: ")
    try:
        project_id = seed(api_url, email, password, args.traces)
    except (SeedError, httpx.HTTPError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"Sent {args.traces} DEMO traces to {PROJECT_NAME!r} (project {project_id}).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
