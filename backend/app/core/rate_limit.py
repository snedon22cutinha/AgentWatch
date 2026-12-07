"""Fixed-window rate limiting in Redis.

If Redis is unavailable (or not configured) requests are allowed and a warning is logged:
losing telemetry or locking every user out would be worse than a temporary lack of limits.
"""

from __future__ import annotations

import asyncio
import logging
import time

from redis.asyncio import Redis
from redis.exceptions import RedisError

from app.core.config import get_settings
from app.core.errors import RateLimitError

logger = logging.getLogger(__name__)

WINDOW_SECONDS = 60
_client: tuple[asyncio.AbstractEventLoop, str, Redis] | None = None


def _redis(url: str) -> Redis:
    """One client per event loop (connections cannot move between loops)."""
    global _client
    loop = asyncio.get_running_loop()
    if _client is None or _client[0] is not loop or _client[1] != url:
        _client = (loop, url, Redis.from_url(url, socket_connect_timeout=0.5, socket_timeout=0.5))
    return _client[2]


async def enforce(key: str, limit: int) -> None:
    """Count one request against ``key``; raise RateLimitError beyond ``limit`` per minute."""
    url = get_settings().redis_url
    if limit <= 0 or not url:
        return
    now = time.time()
    window = int(now // WINDOW_SECONDS)
    try:
        async with _redis(url).pipeline(transaction=True) as pipe:
            pipe.incr(f"aw:rl:{key}:{window}")
            pipe.expire(f"aw:rl:{key}:{window}", WINDOW_SECONDS * 2)
            count, _ = await pipe.execute()
    except (RedisError, OSError, ValueError):
        logger.warning("rate limiter unavailable; allowing request", exc_info=True)
        return
    if count > limit:
        raise RateLimitError(retry_after=max(1, int((window + 1) * WINDOW_SECONDS - now)))
