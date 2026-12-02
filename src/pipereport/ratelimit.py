"""Token-bucket rate limiter.

SEC fair access is a per-requester limit, so every process that talks to sec.gov must share
one budget. With `state_path` set, the bucket state lives in a small JSON file guarded by an
exclusive `flock`, so parallel workers (e.g. one backfill subagent per month) together stay
under the limit instead of each using the full allowance.
"""

from __future__ import annotations

import fcntl
import json
import threading
import time
from pathlib import Path
from typing import Callable


class RateLimiter:
    def __init__(self, rate: float, burst: float = 1.0, state_path: Path | None = None,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        if rate <= 0:
            raise ValueError("rate must be positive")
        if burst < 1:
            raise ValueError("burst must be at least 1")
        self.rate = float(rate)
        self.burst = float(burst)
        self.state_path = Path(state_path) if state_path else None
        self._clock = clock
        self._sleep = sleep
        self._lock = threading.Lock()
        self._mem_state: dict[str, float] | None = None
        if self.state_path:
            self.state_path.parent.mkdir(parents=True, exist_ok=True)

    def cooldown(self, seconds: float) -> None:
        """Pause every user of this bucket (all processes sharing the state file) for `seconds`."""
        with self._lock:
            if self.state_path is None:
                if self._mem_state is None:
                    self._mem_state = self._fresh_state()
                self._mem_state["cooldown_until"] = max(self._mem_state.get("cooldown_until", 0.0),
                                                        self._clock() + seconds)
                return
            with open(self.state_path, "a+", encoding="utf-8") as fh:
                fcntl.flock(fh, fcntl.LOCK_EX)
                try:
                    fh.seek(0)
                    raw = fh.read().strip()
                    try:
                        state = json.loads(raw) if raw else self._fresh_state()
                    except json.JSONDecodeError:
                        state = self._fresh_state()
                    state["cooldown_until"] = max(state.get("cooldown_until", 0.0), self._clock() + seconds)
                    fh.seek(0)
                    fh.truncate()
                    fh.write(json.dumps(state))
                    fh.flush()
                finally:
                    fcntl.flock(fh, fcntl.LOCK_UN)

    def acquire(self, tokens: float = 1.0) -> float:
        """Block until `tokens` are available; return the seconds spent waiting."""
        waited = 0.0
        while True:
            wait = self._try_acquire(tokens)
            if wait <= 0:
                return waited
            self._sleep(wait)
            waited += wait

    # -- internals ---------------------------------------------------------------
    def _fresh_state(self) -> dict[str, float]:
        # Start with a single token so a freshly started process cannot burst.
        return {"tokens": 1.0, "ts": self._clock()}

    def _take(self, state: dict[str, float], tokens: float) -> float:
        now = self._clock()
        until = state.get("cooldown_until", 0.0)
        if now < until:
            return until - now
        elapsed = max(0.0, now - state["ts"])
        state["tokens"] = min(self.burst, state["tokens"] + elapsed * self.rate)
        state["ts"] = now
        # Tolerance: refill arithmetic can land a hair under a whole token, and a sub-nanosecond
        # wait may not move a float clock at all, which would spin forever.
        if state["tokens"] >= tokens - 1e-9:
            state["tokens"] = max(0.0, state["tokens"] - tokens)
            return 0.0
        return (tokens - state["tokens"]) / self.rate

    def _try_acquire(self, tokens: float) -> float:
        with self._lock:
            if self.state_path is None:
                if self._mem_state is None:
                    self._mem_state = self._fresh_state()
                return self._take(self._mem_state, tokens)

            with open(self.state_path, "a+", encoding="utf-8") as fh:
                fcntl.flock(fh, fcntl.LOCK_EX)
                try:
                    fh.seek(0)
                    raw = fh.read().strip()
                    try:
                        state = json.loads(raw) if raw else self._fresh_state()
                    except json.JSONDecodeError:
                        state = self._fresh_state()
                    wait = self._take(state, tokens)
                    fh.seek(0)
                    fh.truncate()
                    fh.write(json.dumps(state))
                    fh.flush()
                finally:
                    fcntl.flock(fh, fcntl.LOCK_UN)
            return wait
