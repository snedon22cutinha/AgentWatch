from __future__ import annotations

import json
import logging
import re

import pytest

from agentwatch import AgentWatch
from agentwatch.errors import AgentWatchConfigError
from tests.helpers import FAST, RecordingTransport

EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.\w+")
SECRET = "jane.doe@example.com"


def scrub(text: str) -> str:
    return EMAIL.sub("[email]", text)


def run(redact, body, **kwargs):
    transport = RecordingTransport()
    watch = AgentWatch(exporter=transport, redact=redact, **{**FAST, **kwargs})
    body(watch)
    watch.shutdown()
    return transport


def everything(watch: AgentWatch) -> None:
    with pytest.raises(ValueError):
        with watch.trace(
            "t",
            user_id=SECRET,
            session_id=SECRET,
            input={"to": SECRET},
            metadata={SECRET: [SECRET, {"nested": SECRET}], "n": 5},
        ) as trace:
            with trace.span("llm", kind="llm", input=SECRET) as span:
                span.set_output(f"mail {SECRET}")
                span.set_metadata("who", SECRET)
            raise ValueError(f"no such user {SECRET}")


def test_every_captured_field_is_redacted():
    transport = run(scrub, everything, metadata={"owner": SECRET})
    sent = json.dumps(transport.payloads)
    assert SECRET not in sent and "[email]" in sent
    trace = transport.payloads[0]["traces"][0]
    assert trace["user_id"] == "[email]" and trace["attributes"]["n"] == 5
    assert "[email]" in trace["error"]["message"] and "[email]" in trace["error"]["stack_trace"]


def test_a_failing_hook_never_sends_the_original(caplog):
    def broken(text: str) -> str:
        raise RuntimeError(f"cannot handle {text}")

    with caplog.at_level(logging.WARNING, logger="agentwatch"):
        transport = run(broken, everything)
    sent = json.dumps(transport.payloads)
    assert SECRET not in sent and "[redaction failed]" in sent
    assert SECRET not in caplog.text  # nor is it logged


def test_a_hook_returning_the_wrong_type_is_replaced():
    transport = run(lambda _: None, everything)
    assert SECRET not in json.dumps(transport.payloads)


@pytest.mark.parametrize("offset", [-20, -10, -3, 0, 5])
def test_a_secret_straddling_the_size_limit_does_not_leak(offset):
    def body(watch):
        with watch.trace("t") as trace:
            trace.set_input("x" * (500 + offset) + " " + SECRET + " " + "y" * 5000)

    sent = run(scrub, body, max_payload_chars=500).payloads[0]["traces"][0]["input"]
    assert "jane" not in sent and len(sent) <= 500


def test_redaction_shrinking_a_cut_value_does_not_expose_its_tail():
    def body(watch):
        with watch.trace("t") as trace:
            # Fills the capture window so that a second address is cut in half at its end.
            trace.set_input("z" * 2000 + " " * 490 + SECRET + "y" * 100)

    transport = run(lambda t: scrub(t.replace("z", "")), body, max_payload_chars=500)
    assert "jane" not in transport.payloads[0]["traces"][0]["input"]


def test_without_a_hook_limits_are_unchanged():
    def body(watch):
        with watch.trace("t") as trace:
            trace.set_input("a" * 5000)

    sent = run(None, body, max_payload_chars=500).payloads[0]["traces"][0]["input"]
    assert len(sent) == 500


def test_redact_must_be_callable():
    with pytest.raises(AgentWatchConfigError):
        AgentWatch(exporter="console", redact="email")  # type: ignore[arg-type]
