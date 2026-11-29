"""In-memory token-bucket rate limiting, per player token AND per IP.

Each (bucket name, key) has `capacity` tokens that refill continuously at capacity/period.
A request takes one token; with none left we answer 429 with Retry-After.

In memory = per process. Fine for one free Render instance; with several instances you'd
move this to Redis (noted in the interview guide's scaling section).
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable


@dataclass
class _Bucket:
    tokens: float
    updated: float


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic, max_keys: int = 50_000):
        self.clock = clock
        self.max_keys = max_keys
        self._buckets: dict[tuple[str, str], _Bucket] = {}

    def hit(self, name: str, key: str, capacity: int, period: float) -> float:
        """Take one token. Returns 0 if allowed, else seconds until a token is available."""
        now = self.clock()
        rate = capacity / period
        b = self._buckets.get((name, key))
        if b is None:
            if len(self._buckets) >= self.max_keys:
                self._buckets.clear()  # crude memory bound; worst case limits reset early
            b = self._buckets[(name, key)] = _Bucket(tokens=float(capacity), updated=now)
        b.tokens = min(capacity, b.tokens + (now - b.updated) * rate)
        b.updated = now
        if b.tokens >= 1:
            b.tokens -= 1
            return 0.0
        return (1 - b.tokens) / rate
