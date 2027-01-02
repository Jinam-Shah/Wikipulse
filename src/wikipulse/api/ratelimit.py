"""In-memory token-bucket rate limiter, one bucket per caller (API key, service, or IP).

Each bucket holds up to `limit` tokens and refills at `limit` per minute, so a caller can
burst up to its limit and then sustain limit/minute. It lives in the API process, which
is right for one instance (Render free tier runs one); several instances would need a
shared store such as Redis (see docs/DECISIONS.md D-047).
"""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Decision:
    allowed: bool
    limit: int
    remaining: int
    retry_after_s: int  # 0 when allowed


class RateLimiter:
    def __init__(self, clock: Callable[[], float] = time.monotonic, idle_ttl_s: float = 600):
        self.clock = clock
        self.idle_ttl_s = idle_ttl_s
        self._buckets: dict[str, tuple[float, float]] = {}  # key -> (tokens, last_seen)
        self._lock = threading.Lock()
        self._last_sweep = clock()

    def hit(self, key: str, limit: int) -> Decision:
        now = self.clock()
        rate = limit / 60.0
        with self._lock:
            tokens, last = self._buckets.get(key, (float(limit), now))
            tokens = min(float(limit), tokens + (now - last) * rate)
            if tokens >= 1.0:
                tokens -= 1.0
                self._buckets[key] = (tokens, now)
                decision = Decision(True, limit, int(tokens), 0)
            else:
                self._buckets[key] = (tokens, now)
                decision = Decision(False, limit, 0, max(1, math.ceil((1.0 - tokens) / rate)))
            if now - self._last_sweep > self.idle_ttl_s:
                self._sweep(now)
        return decision

    def _sweep(self, now: float) -> None:
        """Forget callers idle long enough to be full again (keeps memory bounded)."""
        self._buckets = {k: v for k, v in self._buckets.items() if now - v[1] < self.idle_ttl_s}
        self._last_sweep = now

    def __len__(self) -> int:
        return len(self._buckets)
