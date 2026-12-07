from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest

from agentwatch import AgentWatch
from tests.helpers import FAST, FakeBackend, RecordingTransport


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in (
        "AGENTWATCH_API_KEY",
        "AGENTWATCH_ENDPOINT",
        "AGENTWATCH_PROJECT",
        "AGENTWATCH_ENVIRONMENT",
        "AGENTWATCH_ENABLED",
    ):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def transport() -> RecordingTransport:
    return RecordingTransport()


@pytest.fixture
def make_watch(transport: RecordingTransport) -> Iterator[Callable[..., AgentWatch]]:
    """Factory for clients wired to the in-memory transport with fast timings."""
    created: list[AgentWatch] = []

    def _make(**kwargs: object) -> AgentWatch:
        opts: dict[str, object] = {**FAST, "exporter": transport}
        opts.update(kwargs)
        w = AgentWatch(**opts)  # type: ignore[arg-type]
        created.append(w)
        return w

    yield _make
    for w in created:
        w.shutdown(timeout=1)


@pytest.fixture
def watch(make_watch: Callable[..., AgentWatch]) -> AgentWatch:
    return make_watch()


@pytest.fixture
def backend() -> Iterator[FakeBackend]:
    b = FakeBackend().start()
    yield b
    b.stop()
