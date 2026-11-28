import time
from collections import deque
from threading import Lock


class InMemoryRateLimiter:
    """Thread-safe sliding-window rate limiter for public voice endpoints."""

    def __init__(self, max_requests: int = 60, window_seconds: int = 60) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._lock = Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check(self, key: str, *, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds
        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(current)
            return True

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


voice_rate_limiter = InMemoryRateLimiter(max_requests=60, window_seconds=60)
