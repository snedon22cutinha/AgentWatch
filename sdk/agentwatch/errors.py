"""SDK exceptions.

Only :class:`AgentWatchConfigError` is ever raised to the developer, and only when the client
is constructed with invalid settings. Everything that happens while a traced application is
running (serialisation problems, network failures, a full queue, ...) is caught, logged and
counted -- never raised into user code.
"""

from __future__ import annotations


class AgentWatchError(Exception):
    """Base class for all AgentWatch SDK errors."""


class AgentWatchConfigError(AgentWatchError, ValueError):
    """The client was configured with missing or invalid settings."""


class DeliveryError(AgentWatchError):
    """A telemetry batch could not be delivered.

    Raised by transports and handled by the exporter; it never reaches user code.
    """

    def __init__(
        self,
        message: str,
        *,
        retryable: bool,
        status_code: int | None = None,
        retry_after: float | None = None,
    ) -> None:
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code
        self.retry_after = retry_after
