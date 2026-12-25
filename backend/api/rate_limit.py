"""Lightweight in-process per-IP sliding-window rate limiter."""

import asyncio
from collections import defaultdict, deque
import time
from fastapi import HTTPException, Request


class SlidingWindowRateLimiter:
    """Per-IP sliding-window limiter protecting paid Sarvam endpoints."""

    def __init__(self, *, max_requests: int, window_seconds: int = 60) -> None:
        self._max_requests = max(1, max_requests)
        self._window_seconds = max(1, window_seconds)
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def check(self, key: str) -> None:
        """Raise HTTP 429 if key exceeded max_requests in window_seconds."""
        now = time.monotonic()
        cutoff = now - self._window_seconds
        async with self._lock:
            bucket = self._hits[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_requests:
                raise HTTPException(
                    status_code=429,
                    detail={
                        "error_code": "rate_limit_exceeded",
                        "message": "Rate limit exceeded. Please wait a minute before retrying.",
                    },
                )
            bucket.append(now)


def get_client_ip(request: Request) -> str:
    """Extract client IP safely for rate-limiting buckets."""
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        first = forwarded.split(",")[0].strip()
        if first:
            return first
    if request.client and request.client.host:
        return request.client.host
    return "unknown"
