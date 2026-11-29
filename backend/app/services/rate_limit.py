import time
from collections import deque
from threading import Lock


class InMemoryRateLimiter:
    """Thread-safe sliding-window rate limiter for public voice endpoints."""

    def __init__(
        self,
        max_requests: int = 60,
        window_seconds: int = 60,
        max_buckets: int = 10_000,
    ) -> None:
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self.max_buckets = max_buckets
        self._lock = Lock()
        self._buckets: dict[str, deque[float]] = {}

    def _prune_expired_buckets(self, cutoff: float) -> None:
        stale_keys = [
            bucket_key
            for bucket_key, timestamps in self._buckets.items()
            if not timestamps or timestamps[-1] <= cutoff
        ]
        for bucket_key in stale_keys:
            del self._buckets[bucket_key]

    def check(self, key: str, *, now: float | None = None) -> bool:
        current = time.monotonic() if now is None else now
        cutoff = current - self.window_seconds
        with self._lock:
            if len(self._buckets) >= self.max_buckets:
                self._prune_expired_buckets(cutoff)
            bucket = self._buckets.get(key)
            if bucket is not None:
                while bucket and bucket[0] <= cutoff:
                    bucket.popleft()
                if not bucket:
                    del self._buckets[key]
                    bucket = None
            if bucket is None:
                bucket = deque()
                self._buckets[key] = bucket
            if len(bucket) >= self.max_requests:
                return False
            bucket.append(current)
            return True

    def reset(self) -> None:
        with self._lock:
            self._buckets.clear()


voice_rate_limiter = InMemoryRateLimiter(max_requests=60, window_seconds=60)
