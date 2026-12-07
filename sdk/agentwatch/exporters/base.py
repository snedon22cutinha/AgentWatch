from __future__ import annotations

from typing import Any, Protocol


class Transport(Protocol):
    """Delivers one batch payload. Implementations raise ``DeliveryError`` on failure."""

    def send(self, payload: dict[str, Any]) -> None: ...

    def close(self) -> None: ...
