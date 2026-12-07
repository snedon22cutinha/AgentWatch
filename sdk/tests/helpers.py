"""Test doubles: a recording transport and a real local HTTP server standing in for the backend."""

from __future__ import annotations

import json
import socket
import threading
import time
from collections import deque
from collections.abc import Callable
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from agentwatch.errors import DeliveryError

FAST = dict(flush_interval=0.01, retry_backoff=0.01, max_retry_delay=0.05, shutdown_timeout=2.0)


def wait_until(predicate: Callable[[], bool], timeout: float = 5.0, interval: float = 0.01) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(interval)
    return predicate()


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class RecordingTransport:
    """In-memory transport. ``script`` is a queue of outcomes consumed one per send():
    None = succeed, an Exception = raise it. ``gate`` (if set) blocks sends until opened."""

    def __init__(self) -> None:
        self.payloads: list[dict[str, Any]] = []
        self.attempts = 0
        self.script: deque[BaseException | None] = deque()
        self.gate: threading.Event | None = None
        self.closed = False
        self._lock = threading.Lock()

    def send(self, payload: dict[str, Any]) -> None:
        if self.gate is not None:
            self.gate.wait(10)
        with self._lock:
            self.attempts += 1
            outcome = self.script.popleft() if self.script else None
            if outcome is not None:
                raise outcome
            self.payloads.append(json.loads(json.dumps(payload)))  # must be JSON-serialisable

    def close(self) -> None:
        self.closed = True

    def spans(self) -> list[dict[str, Any]]:
        return [s for p in list(self.payloads) for s in p["spans"]]

    def traces(self) -> list[dict[str, Any]]:
        return [t for p in list(self.payloads) for t in p["traces"]]

    def span(self, name: str) -> dict[str, Any]:
        matches = [s for s in self.spans() if s["name"] == name]
        assert len(matches) == 1, f"expected one span {name!r}, found {len(matches)}"
        return matches[0]

    def trace(self, name: str | None = None) -> dict[str, Any]:
        matches = [t for t in self.traces() if name is None or t["name"] == name]
        assert len(matches) == 1, f"expected one trace {name!r}, found {len(matches)}"
        return matches[0]


class FakeBackend:
    """A real HTTP server speaking just enough of the ingest API to test delivery.

    ``script`` holds (status, headers) responses consumed one per request; once empty it
    answers 202. ``delay`` sleeps before answering (to simulate a slow backend).
    """

    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.script: deque[tuple[int, dict[str, str]]] = deque()
        self.delay = 0.0
        self._lock = threading.Lock()
        backend = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("Content-Length", 0))
                raw = self.rfile.read(length)
                try:
                    body = json.loads(raw)
                except ValueError:
                    body = None
                with backend._lock:
                    backend.requests.append(
                        {
                            "path": self.path,
                            "headers": {k.lower(): v for k, v in self.headers.items()},
                            "body": body,
                            "time": time.monotonic(),
                        }
                    )
                    status, headers = backend.script.popleft() if backend.script else (202, {})
                if backend.delay:
                    time.sleep(backend.delay)
                try:
                    payload = json.dumps({"accepted": True}).encode()
                    self.send_response(status)
                    for k, v in headers.items():
                        self.send_header(k, v)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except (BrokenPipeError, ConnectionResetError):
                    pass  # the client gave up (timeout)

            def log_message(self, *args: Any) -> None:
                pass

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_address[1]}"

    def start(self) -> FakeBackend:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def respond(self, *responses: tuple[int, dict[str, str]] | int) -> None:
        for r in responses:
            self.script.append((r, {}) if isinstance(r, int) else r)

    def bodies(self) -> list[dict[str, Any]]:
        return [r["body"] for r in list(self.requests)]

    def spans(self) -> list[dict[str, Any]]:
        return [s for b in self.bodies() for s in b["spans"]]

    def traces(self) -> list[dict[str, Any]]:
        return [t for b in self.bodies() for t in b["traces"]]


def delivery_error(retryable: bool = True, **kw: Any) -> DeliveryError:
    return DeliveryError("boom", retryable=retryable, **kw)
