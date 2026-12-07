"""SDK configuration: explicit arguments, then ``AGENTWATCH_*`` environment variables."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

from agentwatch.errors import AgentWatchConfigError

logger = logging.getLogger("agentwatch")

INGEST_PATH = "/api/v1/ingest/batch"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "[::1]"}
_FALSE = {"0", "false", "no", "off"}


@dataclass(frozen=True)
class AgentWatchConfig:
    """Validated, immutable client settings. ``api_key`` is hidden from ``repr``."""

    api_key: str | None = field(repr=False)
    endpoint: str | None
    project: str | None = None
    environment: str | None = None
    metadata: Mapping[str, Any] = field(default_factory=dict)
    enabled: bool = True
    capture_io: bool = True
    sample_rate: float = 1.0
    # delivery
    timeout: float = 5.0
    max_retries: int = 3
    retry_backoff: float = 0.5
    max_retry_delay: float = 30.0
    flush_interval: float = 2.0
    max_batch_size: int = 100
    max_queue_size: int = 10_000
    shutdown_timeout: float = 5.0
    # size limits
    max_payload_chars: int = 10_000

    @property
    def ingest_url(self) -> str:
        return f"{self.endpoint or ''}{INGEST_PATH}"


def _env_bool(name: str) -> bool | None:
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return None
    return raw.strip().lower() not in _FALSE


def build_config(
    *,
    api_key: str | None = None,
    endpoint: str | None = None,
    project: str | None = None,
    environment: str | None = None,
    metadata: Mapping[str, Any] | None = None,
    enabled: bool | None = None,
    capture_io: bool = True,
    sample_rate: float = 1.0,
    timeout: float = 5.0,
    max_retries: int = 3,
    retry_backoff: float = 0.5,
    max_retry_delay: float = 30.0,
    flush_interval: float = 2.0,
    max_batch_size: int = 100,
    max_queue_size: int = 10_000,
    shutdown_timeout: float = 5.0,
    max_payload_chars: int = 10_000,
    needs_http: bool = True,
) -> AgentWatchConfig:
    """Resolve and validate settings. Raises :class:`AgentWatchConfigError` listing every problem.

    ``needs_http`` is False when a non-HTTP exporter is used (console, custom), in which case
    the API key and endpoint are optional.
    """
    env = os.environ
    if enabled is None:
        enabled = _env_bool("AGENTWATCH_ENABLED")
        enabled = True if enabled is None else enabled
    api_key = api_key if api_key is not None else env.get("AGENTWATCH_API_KEY")
    endpoint = endpoint if endpoint is not None else env.get("AGENTWATCH_ENDPOINT")
    project = project if project is not None else env.get("AGENTWATCH_PROJECT")
    environment = environment if environment is not None else env.get("AGENTWATCH_ENVIRONMENT")

    problems: list[str] = []
    need_credentials = enabled and needs_http

    if isinstance(api_key, str):
        api_key = api_key.strip()
    if api_key is not None and (not isinstance(api_key, str) or not api_key):
        api_key = None
    if api_key is not None and any(c.isspace() or ord(c) < 32 for c in api_key):
        problems.append("api_key must not contain whitespace or control characters")
    if need_credentials and api_key is None:
        problems.append("api_key is required (pass api_key=... or set AGENTWATCH_API_KEY)")

    if isinstance(endpoint, str):
        endpoint = endpoint.strip().rstrip("/") or None
    if need_credentials and endpoint is None:
        problems.append("endpoint is required (pass endpoint=... or set AGENTWATCH_ENDPOINT)")
    if endpoint is not None:
        parts = urlsplit(endpoint)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            problems.append(
                f"endpoint must be an http(s) URL such as http://localhost:8000, got {endpoint!r}"
            )
        elif parts.scheme == "http" and parts.hostname not in _LOCAL_HOSTS and need_credentials:
            logger.warning(
                "AgentWatch endpoint %s uses plain http: the API key is sent unencrypted. "
                "Use https outside local development.",
                parts.hostname,
            )

    def positive(name: str, value: float, *, allow_zero: bool = False) -> None:
        ok = isinstance(value, int | float) and not isinstance(value, bool)
        if not ok or value < 0 or (value == 0 and not allow_zero):
            bound = ">= 0" if allow_zero else "> 0"
            problems.append(f"{name} must be a number {bound}, got {value!r}")

    positive("timeout", timeout)
    positive("max_retries", max_retries, allow_zero=True)
    positive("retry_backoff", retry_backoff, allow_zero=True)
    positive("max_retry_delay", max_retry_delay, allow_zero=True)
    positive("flush_interval", flush_interval)
    positive("max_batch_size", max_batch_size)
    positive("max_queue_size", max_queue_size)
    positive("shutdown_timeout", shutdown_timeout, allow_zero=True)
    positive("max_payload_chars", max_payload_chars)
    if not isinstance(sample_rate, int | float) or not 0.0 <= sample_rate <= 1.0:
        problems.append(f"sample_rate must be between 0.0 and 1.0, got {sample_rate!r}")
    if metadata is not None and not isinstance(metadata, Mapping):
        problems.append("metadata must be a mapping")

    if problems:
        raise AgentWatchConfigError("Invalid AgentWatch configuration: " + "; ".join(problems))

    return AgentWatchConfig(
        api_key=api_key,
        endpoint=endpoint,
        project=project or None,
        environment=environment or None,
        metadata=dict(metadata or {}),
        enabled=bool(enabled),
        capture_io=capture_io,
        sample_rate=float(sample_rate),
        timeout=float(timeout),
        max_retries=int(max_retries),
        retry_backoff=float(retry_backoff),
        max_retry_delay=float(max_retry_delay),
        flush_interval=float(flush_interval),
        max_batch_size=int(max_batch_size),
        max_queue_size=int(max_queue_size),
        shutdown_timeout=float(shutdown_timeout),
        max_payload_chars=int(max_payload_chars),
    )
