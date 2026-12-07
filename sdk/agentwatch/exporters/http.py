from __future__ import annotations

import json
import logging
import os
import ssl
import threading
import urllib.request
from typing import Any
from urllib.parse import urlsplit

import httpx

from agentwatch._version import __version__
from agentwatch.config import AgentWatchConfig
from agentwatch.errors import DeliveryError

logger = logging.getLogger("agentwatch")

_RETRYABLE_STATUS = {408, 425, 429}
_MAX_RETRY_AFTER = 60.0


def _parse_retry_after(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return min(max(float(value), 0.0), _MAX_RETRY_AFTER)
    except ValueError:
        return None  # HTTP-date form is not supported; fall back to normal backoff


def _resolve_proxy(url: str) -> str | None:
    """Proxy for ``url`` from the environment / OS settings, honouring NO_PROXY.

    Resolved once, in the constructing process. httpx would otherwise do this lookup every time
    a client is created, and on macOS ``urllib.request.getproxies()`` (SystemConfiguration)
    segfaults inside a forked child -- which would crash a gunicorn/multiprocessing worker the
    first time it sent telemetry.
    """
    try:
        parts = urlsplit(url)
        if urllib.request.proxy_bypass(parts.hostname or ""):
            return None
        return urllib.request.getproxies().get(parts.scheme)
    except Exception:
        logger.debug("agentwatch: proxy lookup failed", exc_info=True)
        return None


def _resolve_verify() -> ssl.SSLContext | bool:
    """TLS verification setting; honours SSL_CERT_FILE / SSL_CERT_DIR like httpx's trust_env."""
    cafile = os.environ.get("SSL_CERT_FILE") or None
    capath = os.environ.get("SSL_CERT_DIR") or None
    if cafile or capath:
        try:
            return ssl.create_default_context(cafile=cafile, capath=capath)
        except Exception:
            logger.warning("agentwatch: could not load SSL_CERT_FILE/SSL_CERT_DIR; using defaults")
    return True


class HttpTransport:
    """Sends batches to ``POST {endpoint}/api/v1/ingest/batch`` with the project API key.

    The httpx client is created lazily, on the exporter's worker thread, so it is never shared
    across threads or inherited through ``fork``.
    """

    def __init__(self, config: AgentWatchConfig) -> None:
        self._url = config.ingest_url
        self._timeout = httpx.Timeout(config.timeout, connect=min(config.timeout, 3.0))
        self._headers = {
            "X-AgentWatch-Key": config.api_key or "",
            "Content-Type": "application/json",
            "User-Agent": f"agentwatch-python/{__version__}",
        }
        self._proxy = _resolve_proxy(config.ingest_url)
        self._verify = _resolve_verify()
        self._client: httpx.Client | None = None
        self._lock = threading.Lock()

    def _get_client(self) -> httpx.Client:
        with self._lock:
            if self._client is None:
                # trust_env=False: proxy and CA settings were resolved once in __init__ (see
                # _resolve_proxy), so creating a client never touches OS settings again.
                self._client = httpx.Client(
                    timeout=self._timeout,
                    headers=self._headers,
                    proxy=self._proxy,
                    verify=self._verify,
                    trust_env=False,
                )
            return self._client

    def send(self, payload: dict[str, Any]) -> None:
        try:
            body = json.dumps(payload, default=str, separators=(",", ":")).encode()
        except (TypeError, ValueError) as exc:
            raise DeliveryError(f"payload is not serialisable: {exc}", retryable=False) from exc

        try:
            response = self._get_client().post(self._url, content=body)
        except httpx.TimeoutException as exc:
            raise DeliveryError("request timed out", retryable=True) from exc
        except httpx.TransportError as exc:
            raise DeliveryError(f"network error: {type(exc).__name__}", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise DeliveryError(f"http error: {type(exc).__name__}", retryable=False) from exc

        status = response.status_code
        if 200 <= status < 300:
            return
        if status in (401, 403):
            raise DeliveryError(
                f"authentication failed (HTTP {status}); check the API key and that it is "
                "not revoked",
                retryable=False,
                status_code=status,
            )
        retryable = status >= 500 or status in _RETRYABLE_STATUS
        raise DeliveryError(
            f"server returned HTTP {status}",
            retryable=retryable,
            status_code=status,
            retry_after=_parse_retry_after(response.headers.get("Retry-After")),
        )

    def reset_after_fork(self) -> None:
        """Forget the parent's connections (without closing them) in a forked child."""
        self._lock = threading.Lock()
        self._client = None

    def close(self) -> None:
        with self._lock:
            client, self._client = self._client, None
        if client is not None:
            try:
                client.close()
            except Exception:
                logger.debug("agentwatch: closing http client failed", exc_info=True)
