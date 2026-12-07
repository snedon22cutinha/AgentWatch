"""Operator commands.  ``python -m app.cli load-pricing prices.json``

Loads GLOBAL default model prices (visible, read-only, to every project). The file is a JSON
list of objects shaped like the project pricing API, e.g.::

    [{"provider": "openai", "model": "my-model", "input_price_per_mtok": "1.00",
      "output_price_per_mtok": "2.00", "cached_input_price_per_mtok": "0.50",
      "source_note": "provider price page, checked 2026-01-01"}]

No prices are bundled with AgentWatch: copy them from the provider's current price page.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

from pydantic import TypeAdapter, ValidationError

from app.db.session import dispose_engine, get_session_factory
from app.schemas.pricing import PricingCreate
from app.services.pricing import load_global_pricing


async def _load_pricing(path: Path) -> int:
    entries = TypeAdapter(list[PricingCreate]).validate_python(json.loads(path.read_text()))
    async with get_session_factory()() as session:
        created = await load_global_pricing(session, entries)
    await dispose_engine()
    return len(created)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.cli", description=__doc__.splitlines()[0])
    sub = parser.add_subparsers(dest="command", required=True)
    load = sub.add_parser("load-pricing", help="load global default prices from a JSON file")
    load.add_argument("file", type=Path)
    args = parser.parse_args(argv)
    try:
        count = asyncio.run(_load_pricing(args.file))
    except (OSError, ValueError, ValidationError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(f"loaded {count} price entr{'y' if count == 1 else 'ies'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
