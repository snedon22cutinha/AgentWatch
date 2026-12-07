from __future__ import annotations

import json
import sys
from typing import Any, TextIO


class ConsoleTransport:
    """Debug transport: prints each batch as JSON instead of sending it anywhere."""

    def __init__(self, stream: TextIO | None = None) -> None:
        self._stream = stream

    def send(self, payload: dict[str, Any]) -> None:
        stream = self._stream or sys.stderr
        stream.write(json.dumps(payload, indent=2, default=str) + "\n")
        stream.flush()

    def close(self) -> None:
        pass
