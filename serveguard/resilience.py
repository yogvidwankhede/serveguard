"""Circuit breaker and retry budget for the upstream model server."""
import collections
import random
import time


class CircuitBreaker:
    """Open when the failure ratio over the last `window` outcomes reaches `ratio`.

    While open, requests fail fast. After `cooldown` seconds one probe is let through
    (half-open); its outcome closes or re-opens the circuit.
    """

    CLOSED, HALF_OPEN, OPEN = 0, 1, 2

    def __init__(self, window=20, min_volume=10, ratio=0.5, cooldown=5.0, clock=time.monotonic):
        self.min_volume, self.ratio, self.cooldown = min_volume, ratio, cooldown
        self._clock = clock
        self._outcomes = collections.deque(maxlen=window)
        self.state, self._opened_at, self._probing = self.CLOSED, 0.0, False

    def allow(self):
        """Return a permit, or None if the request must be rejected.

        Pass the permit to `record` exactly once.
        """
        if self.state == self.CLOSED:
            return "normal"
        if self.state == self.OPEN and self._clock() - self._opened_at >= self.cooldown:
            self.state = self.HALF_OPEN
        if self.state == self.HALF_OPEN and not self._probing:
            self._probing = True
            return "probe"
        return None

    def retry_after(self):
        return max(0.0, self.cooldown - (self._clock() - self._opened_at))

    def record(self, permit, ok):
        """`ok` is True, False, or None when the outcome says nothing about upstream health."""
        if permit == "probe":
            self._probing = False
            if ok is True:
                self.state = self.CLOSED
                self._outcomes.clear()
            elif ok is False:
                self._open()
            return
        if ok is None or self.state != self.CLOSED:
            return  # stragglers from before the circuit opened do not count
        self._outcomes.append(ok)
        failures = self._outcomes.count(False)
        if len(self._outcomes) >= self.min_volume and failures / len(self._outcomes) >= self.ratio:
            self._open()

    def _open(self):
        self.state, self._opened_at = self.OPEN, self._clock()
        self._outcomes.clear()


class RetryBudget:
    """Retries may add at most `fraction` extra load (plus a small reserve).

    Without a budget, per-request retries multiply traffic exactly when the server is sick.
    """

    def __init__(self, fraction=0.1, reserve=10):
        self.fraction, self.reserve, self.balance = fraction, reserve, float(reserve)

    def deposit(self):
        self.balance = min(self.reserve, self.balance + self.fraction)

    def withdraw(self):
        if self.balance < 1:
            return False
        self.balance -= 1
        return True


def backoff(attempt, base=0.05, cap=1.0, rng=random.random):
    """Exponential backoff with full jitter; `attempt` starts at 0."""
    return rng() * min(cap, base * 2 ** attempt)
