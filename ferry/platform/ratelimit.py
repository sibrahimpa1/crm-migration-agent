"""Rate limits: a token bucket per caller. Each may spend `per_minute` requests a minute with a burst
of the same size; a refused request gets the seconds until the next token for Retry-After."""
import threading
from collections import OrderedDict


class RateLimiter:
    def __init__(self, per_minute, clock, max_callers=10000):
        self.per_minute, self.clock, self.max_callers = per_minute, clock, max_callers
        self.buckets, self.lock = OrderedDict(), threading.Lock()

    def take(self, key):
        """Returns (allowed, retry_after_seconds)."""
        rate = self.per_minute() if callable(self.per_minute) else self.per_minute
        now = self.clock()
        with self.lock:
            tokens, last = self.buckets.pop(key, (float(rate), now))
            tokens = min(float(rate), tokens + max(0.0, now - last) * rate / 60.0)
            ok = tokens >= 1
            self.buckets[key] = (tokens - 1 if ok else tokens, now)
            while len(self.buckets) > self.max_callers:      # callers who went quiet are forgotten first
                self.buckets.popitem(last=False)
            return (True, 0) if ok else (False, max(1, int(-(-(1 - tokens) * 60 // rate))))
