"""Small in-process sliding-window rate limiter (the app runs as one process)."""
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request

_hits: dict[tuple[str, str], deque[float]] = defaultdict(deque)


def rate_limit(bucket: str, per_minute: int):
    """FastAPI dependency allowing `per_minute` calls per client address."""

    async def check(request: Request) -> None:
        now = time.monotonic()
        hits = _hits[(bucket, request.client.host if request.client else "unknown")]
        while hits and now - hits[0] > 60:
            hits.popleft()
        if len(hits) >= per_minute:
            raise HTTPException(429, "Too many requests. Try again in a minute.",
                                headers={"Retry-After": str(int(61 - (now - hits[0])))})
        hits.append(now)

    return check
