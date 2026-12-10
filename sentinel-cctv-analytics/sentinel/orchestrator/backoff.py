"""Exponential backoff with jitter, plus a restart-rate circuit breaker."""

from __future__ import annotations

import random
import time
from collections import deque


class Backoff:
    """1 s, 2 s, 4 s ... capped, each +/- jitter. reset() after a healthy run."""

    def __init__(self, base: float = 1.0, cap: float = 30.0, jitter: float = 0.2, rng=None):
        self.base, self.cap, self.jitter = base, cap, jitter
        self.attempt = 0
        self._rng = rng or random.Random()

    def next_delay(self) -> float:
        raw = min(self.cap, self.base * (2 ** self.attempt))
        self.attempt += 1
        return raw * (1 + self._rng.uniform(-self.jitter, self.jitter))

    def reset(self) -> None:
        self.attempt = 0


class RestartBreaker:
    """Trips when more than `max_restarts` happen inside `window_s` (QUARANTINED)."""

    def __init__(self, max_restarts: int = 5, window_s: float = 300.0, clock=time.monotonic):
        self.max_restarts, self.window_s, self.clock = max_restarts, window_s, clock
        self.history: deque[float] = deque()

    def record_restart(self) -> bool:
        """Record one restart. Returns True if the breaker is now tripped."""
        now = self.clock()
        self.history.append(now)
        while self.history and now - self.history[0] > self.window_s:
            self.history.popleft()
        return len(self.history) > self.max_restarts
