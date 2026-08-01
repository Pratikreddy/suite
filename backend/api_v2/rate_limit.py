"""Process-local fixed-window throttling with no durable-read side effects."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass


@dataclass
class _Bucket:
    window: int
    used: int


class InMemoryRateLimiter:
    """A bounded, fail-closed in-process limiter.

    Redis can replace this adapter at cutover, but PostgreSQL is deliberately
    never used for read throttling: successful GETs must perform zero writes.
    """

    def __init__(self, *, max_buckets: int = 20_000) -> None:
        self._max_buckets = max(100, int(max_buckets))
        self._buckets: dict[str, _Bucket] = {}
        self._lock = threading.Lock()

    def consume(self, key: str, *, limit: int, window_seconds: int, cost: int = 1) -> bool:
        now_window = int(time.monotonic() // window_seconds)
        with self._lock:
            bucket = self._buckets.get(key)
            if bucket is None or bucket.window != now_window:
                bucket = _Bucket(window=now_window, used=0)
                self._buckets[key] = bucket
            if bucket.used + cost > limit:
                return False
            bucket.used += cost
            if len(self._buckets) > self._max_buckets:
                cutoff = now_window - 1
                self._buckets = {
                    item_key: item
                    for item_key, item in self._buckets.items()
                    if item.window >= cutoff
                }
            return True
