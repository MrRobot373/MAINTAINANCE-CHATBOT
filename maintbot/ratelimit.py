"""In-memory request limits. Counts are per process, so run a single worker."""

import threading
import time
from collections import deque


class RateLimiter:
    def __init__(self, per_minute: int, per_day: float = float("inf"), clock=time.monotonic):
        self._per_minute = per_minute
        self._per_day = per_day
        self._clock = clock
        self._lock = threading.Lock()
        self._recent: dict[str, deque] = {}
        self._day_start = clock()
        self._day_count = 0

    def check(self, client: str) -> int:
        """Record a request. Returns 0 when allowed, else the seconds to wait."""
        now = self._clock()
        with self._lock:
            if now - self._day_start >= 86400:
                self._day_start, self._day_count = now, 0
            if self._day_count >= self._per_day:
                return int(86400 - (now - self._day_start)) + 1
            for key in [k for k, times in self._recent.items() if now - times[-1] >= 60]:
                del self._recent[key]
            times = self._recent.setdefault(client, deque())
            while times and now - times[0] >= 60:
                times.popleft()
            if len(times) >= self._per_minute:
                return int(60 - (now - times[0])) + 1
            times.append(now)
            self._day_count += 1
            return 0
