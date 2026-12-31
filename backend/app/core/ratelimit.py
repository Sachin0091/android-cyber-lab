"""Redis fixed-window rate limiting."""
from __future__ import annotations

import logging
import time

from fastapi import HTTPException, Request, status

from app.core.config import get_settings
from app.core.redis import get_redis

log = logging.getLogger("ratelimit")


def client_ip(request: Request) -> str:
    settings = get_settings()
    if settings.trust_proxy_headers:
        fwd = request.headers.get("x-forwarded-for")
        if fwd:
            return fwd.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


async def hit(bucket: str, key: str, limit: int, window_seconds: int = 60) -> tuple[bool, int]:
    """Increment counter; return (allowed, retry_after_seconds)."""
    window = int(time.time() // window_seconds)
    redis_key = f"rl:{bucket}:{key}:{window}"
    try:
        r = get_redis()
        count = await r.incr(redis_key)
        if count == 1:
            await r.expire(redis_key, window_seconds + 1)
    except Exception:  # fail-open on Redis outage but log loudly
        log.exception("rate limiter unavailable")
        return True, 0
    if count > limit:
        retry = window_seconds - int(time.time() % window_seconds)
        return False, retry
    return True, 0


def rate_limit(bucket: str, limit_attr: str):
    """FastAPI dependency factory: limit by client IP for a named bucket."""

    async def _dep(request: Request) -> None:
        limit = getattr(get_settings(), limit_attr)
        allowed, retry = await hit(bucket, client_ip(request), limit)
        if not allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Rate limit exceeded",
                headers={"Retry-After": str(retry)},
            )

    return _dep
