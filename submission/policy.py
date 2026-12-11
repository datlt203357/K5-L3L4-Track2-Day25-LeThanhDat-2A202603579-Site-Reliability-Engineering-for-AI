"""Gateway reliability policy — THIS is the file you edit (Parts B and C).

The frozen gateway (vlab/gateway.py) imports this module and calls the hooks
below on every request. The starter version runs, but it is naive on purpose:
no retry, no circuit breaker, no per-tenant limit, no load shedding. Measure
it first (`make baseline`, `make chaos`), then improve one hook at a time and
measure again. Keep every change you can justify with a number.

Rules: standard library only; do not import from vlab/; keep hook signatures.
"""
from __future__ import annotations

import random
import threading
import time

# --------------------------------------------------------------------------
# Tunables. The lab reads these; justify each value in REPORT.md.
# --------------------------------------------------------------------------
CONFIG = {
    "primary_model": "main-large",
    "fallback_model": "fallback-small",          # e.g. "fallback-small"; None = no fallback
    "max_attempts": 3,               # total tries per model (1 = no retry)
    "request_timeout_s": 10.0,       # per provider call
    "max_inflight": 10,              # gateway shedding threshold (C)
    "tenant_rate_per_s": 10.0,       # token-bucket refill per tenant, requests/s (C)
    "tenant_burst": 12,              # token-bucket capacity per tenant (C)
    "breaker_failure_threshold": 5,  # consecutive failures that open the breaker (B)
    "breaker_reset_s": 2.0,          # how long the breaker stays open (B)
}


# --------------------------------------------------------------------------
# B1 · Retry with backoff
# --------------------------------------------------------------------------
def backoff_delay(attempt: int, retry_after_s: float | None, rng: random.Random) -> float:
    """Return a jittered exponential delay for retry 1 or later."""
    delay_limit_s = min(0.2, 0.05 * 2 ** (attempt - 1))
    jittered_delay_s = rng.uniform(0.0, delay_limit_s)
    return max(jittered_delay_s, retry_after_s or 0.0)


def is_retryable(status: int) -> bool:
    """Retry transient service-unavailable responses."""
    return status == 503


# --------------------------------------------------------------------------
# B2 · Circuit breaker (one instance per model)
# --------------------------------------------------------------------------
class CircuitBreaker:
    """Open after consecutive failures and admit one recovery probe after a cooldown."""

    def __init__(self, failure_threshold: int, reset_s: float):
        self.failure_threshold = failure_threshold
        self.reset_s = reset_s
        self.state = "closed"
        self._failures = 0
        self._opened_at = 0.0
        self._lock = threading.Lock()
        self._generation = 0
        self._admission = threading.local()

    def allow(self) -> bool:
        with self._lock:
            if self.state == "half-open":
                return False
            if self.state == "open":
                if now() - self._opened_at < self.reset_s:
                    return False
                self.state = "half-open"
            # The gateway admits once per request and records each retry's result.
            self._admission.generation = self._generation
            return True

    def record(self, success: bool) -> None:
        with self._lock:
            if self.state == "open":
                return

            # Ignore calls admitted before the breaker opened.
            default_generation = self._generation if self.state == "closed" else None
            if getattr(self._admission, "generation", default_generation) != self._generation:
                return

            if self.state == "half-open":
                if success:
                    self.state = "closed"
                    self._failures = 0
                else:
                    self._open()
                return

            if success:
                self._failures = 0
                return

            self._failures += 1
            if self._failures >= self.failure_threshold:
                self._open()

    def _open(self) -> None:
        self.state = "open"
        self._opened_at = now()
        self._generation += 1


# --------------------------------------------------------------------------
# C1 · Per-tenant token bucket
# --------------------------------------------------------------------------
class TokenBucket:
    """Limit each tenant to a sustained request rate with a bounded burst."""

    def __init__(self, rate_per_s: float, burst: int):
        self.rate_per_s = rate_per_s
        self.burst = burst
        self.lock = threading.Lock()
        self._tokens = float(burst)
        self._last_refill = now()

    def allow(self) -> bool:
        with self.lock:
            current_time = now()
            elapsed = current_time - self._last_refill
            self._tokens = min(self.burst, self._tokens + elapsed * self.rate_per_s)
            self._last_refill = current_time
            if self._tokens < 1.0:
                return False
            self._tokens -= 1.0
            return True


# --------------------------------------------------------------------------
# C2 · Admission control / load shedding
# --------------------------------------------------------------------------
def should_shed(inflight: int, recent_p95_ttft_ms: float | None) -> bool:
    """Reject new requests once the in-flight count reaches the queueing limit."""
    return inflight >= CONFIG["max_inflight"]


def now() -> float:
    return time.monotonic()
