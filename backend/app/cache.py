"""A tiny in-memory TTL cache for HTTP responses.

This is the only "storage" of movie data in the system: it lives in process memory, entries
expire after a few minutes, and everything is gone on restart. It exists purely for speed
(e.g. autocomplete typing "ince", "incep", "incept" re-uses discover/search pages).
"""

from __future__ import annotations

import time
from collections import OrderedDict
from typing import Any, Callable


class TTLCache:
    def __init__(self, ttl_seconds: float, max_items: int = 2000, clock: Callable[[], float] = time.monotonic):
        self.ttl = ttl_seconds
        self.max_items = max_items
        self.clock = clock
        self._data: OrderedDict[str, tuple[float, Any]] = OrderedDict()

    def get(self, key: str) -> Any | None:
        item = self._data.get(key)
        if item is None:
            return None
        expires, value = item
        if self.clock() >= expires:
            del self._data[key]
            return None
        self._data.move_to_end(key)
        return value

    def set(self, key: str, value: Any) -> None:
        self._data[key] = (self.clock() + self.ttl, value)
        self._data.move_to_end(key)
        while len(self._data) > self.max_items:
            self._data.popitem(last=False)  # evict least recently used
