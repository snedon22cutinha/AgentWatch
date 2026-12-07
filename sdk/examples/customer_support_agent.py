"""Instrumenting a customer-support AI agent with AgentWatch.

The knowledge base and the "LLM" below are STUBS so this example runs without any external
service; their token counts are fixed demo values, not real usage. Swap them for your own
search and model calls -- the AgentWatch parts stay the same.

Run against a backend (needs a project API key):

    export AGENTWATCH_API_KEY=aw_...
    export AGENTWATCH_ENDPOINT=http://localhost:8000
    python examples/customer_support_agent.py

Or just print what would be sent, with no backend and no key:

    python examples/customer_support_agent.py --console
"""

from __future__ import annotations

import asyncio
import sys
import time

from agentwatch import AgentWatch

# --- stubs (replace with real code) -------------------------------------------------------

KNOWLEDGE_BASE = {
    "refund policy": "Refunds are available within 30 days of purchase with a receipt.",
    "shipping": "Standard shipping takes 3-5 business days.",
}


def search_documents(query: str) -> str:
    time.sleep(0.02)  # pretend to hit a search index
    for topic, text in KNOWLEDGE_BASE.items():
        if topic in query.lower():
            return text
    raise LookupError(f"no document found for {query!r}")


def generate_answer(question: str, context: str) -> tuple[str, int, int]:
    """Stub LLM: returns (answer, input_tokens, output_tokens) -- demo numbers only."""
    time.sleep(0.05)
    return f"Here's what I found: {context}", 120, 24


# --- the instrumented agent ----------------------------------------------------------------


def answer_ticket(watch: AgentWatch, question: str, user_id: str) -> str:
    with watch.trace(
        "customer-support-agent",
        user_id=user_id,
        metadata={"channel": "web-chat", "ticket_priority": "normal"},
    ) as trace:
        trace.set_input(question)

        try:
            with trace.span("knowledge-search", kind="tool") as span:
                span.set_input(question)
                context = search_documents(question)
                span.set_output(context)
        except LookupError:
            # The span above is recorded as failed, but we handle the error, so the trace itself
            # still succeeds with a fallback answer.
            context = "No article found."

        with trace.span("llm-response", kind="llm") as span:
            span.set_input({"question": question, "context": context})
            answer, tokens_in, tokens_out = generate_answer(question, context)
            span.set_llm(
                provider="demo-stub",
                model="stub-model",
                input_tokens=tokens_in,
                output_tokens=tokens_out,
            )
            span.set_output(answer)

        trace.set_output(answer)
        return answer


async def answer_ticket_async(watch: AgentWatch, question: str) -> str:
    """The same thing in async code: `async with` and awaits work exactly the same way."""
    async with watch.trace("customer-support-agent-async") as trace:
        trace.set_input(question)
        async with trace.span("knowledge-search", kind="tool"):
            context = await asyncio.to_thread(search_documents, question)
        async with trace.span("llm-response", kind="llm") as span:
            answer, tokens_in, tokens_out = await asyncio.to_thread(
                generate_answer, question, context
            )
            span.set_llm(model="stub-model", input_tokens=tokens_in, output_tokens=tokens_out)
        trace.set_output(answer)
        return answer


def main() -> int:
    if "--console" in sys.argv:
        watch = AgentWatch(exporter="console", environment="example")
    else:
        # api_key / endpoint can also come from AGENTWATCH_API_KEY / AGENTWATCH_ENDPOINT
        watch = AgentWatch(environment="example")

    with watch:  # flushes pending telemetry on exit
        print(answer_ticket(watch, "What is your refund policy?", user_id="customer-42"))
        print(answer_ticket(watch, "Do you sell gift cards?", user_id="customer-43"))
        print(asyncio.run(answer_ticket_async(watch, "How long does shipping take?")))

    stats = watch.stats()
    print(
        f"telemetry: sent {stats['sent_traces']} traces / {stats['sent_spans']} spans, "
        f"{stats['lost_items']} lost"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
