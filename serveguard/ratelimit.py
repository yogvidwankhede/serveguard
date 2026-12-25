"""Per-client token buckets for requests per second and requested output tokens per minute.

State is per process: N replicas allow up to N times the configured rate.
"""
import time


class TokenBucket:
    def __init__(self, rate, burst, clock=time.monotonic):
        self.rate, self.burst, self._clock = rate, burst, clock
        self.level, self._at = float(burst), clock()

    def _refill(self):
        now = self._clock()
        self.level = min(self.burst, self.level + (now - self._at) * self.rate)
        self._at = now

    def take(self, cost):
        """Return 0 if `cost` was taken, else seconds until it would fit.

        A cost larger than the burst can never fit and returns infinity.
        """
        self._refill()
        if cost > self.burst:
            return float("inf")
        if cost <= self.level:
            self.level -= cost
            return 0.0
        return (cost - self.level) / self.rate

    def refund(self, cost):
        self._refill()
        self.level = min(self.burst, self.level + cost)


class RateLimiter:
    def __init__(self, requests_per_s=None, burst=None, tokens_per_min=None, clock=time.monotonic):
        self._rps, self._burst, self._tpm = requests_per_s, burst, tokens_per_min
        self._clock = clock
        self._buckets = {}  # keyed by configured client name, so bounded

    def _for(self, client):
        if client not in self._buckets:
            requests = tokens = None
            if self._rps:
                requests = TokenBucket(self._rps, self._burst or max(1, self._rps), self._clock)
            if self._tpm:
                tokens = TokenBucket(self._tpm / 60, self._tpm, self._clock)
            self._buckets[client] = (requests, tokens)
        return self._buckets[client]

    def take(self, client, tokens):
        """(0, None) if allowed, else (retry_after_seconds, which limit)."""
        requests, budget = self._for(client)
        if requests and (wait := requests.take(1)):
            return wait, "requests"
        if budget and (wait := budget.take(tokens)):
            if requests:
                requests.refund(1)
            return wait, "tokens"
        return 0.0, None

    def refund(self, client, tokens):
        """Give back a charge for a request that never reached the model."""
        requests, budget = self._for(client)
        if requests:
            requests.refund(1)
        if budget:
            budget.refund(tokens)
