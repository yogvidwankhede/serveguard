import contextlib
import io
import json
import tempfile
import unittest

from serveguard import auth
from serveguard.__main__ import parse
from serveguard.admission import Admission, Overloaded
from serveguard.gateway import Gateway
from serveguard.ratelimit import TokenBucket
from serveguard.resilience import CircuitBreaker, RetryBudget, backoff


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class Units(unittest.TestCase):
    def test_token_bucket(self):
        clock = Clock()
        bucket = TokenBucket(rate=2, burst=4, clock=clock)
        self.assertEqual([0, 0, 0, 0], [bucket.take(1) for _ in range(4)])
        self.assertAlmostEqual(0.5, bucket.take(1))
        clock.now = 100
        self.assertEqual(0, bucket.take(4))
        self.assertEqual(float("inf"), bucket.take(5))

    def test_breaker_reopens_on_failed_probe_and_ignores_stragglers(self):
        clock = Clock()
        b = CircuitBreaker(window=2, min_volume=2, ratio=0.5, cooldown=1, clock=clock)
        old = b.allow()
        for _ in range(2):
            b.record(b.allow(), False)
        self.assertIsNone(b.allow())
        b.record(old, True)
        self.assertEqual(b.OPEN, b.state)
        clock.now = 2
        probe = b.allow()
        self.assertIsNone(b.allow(), "only one probe at a time")
        b.record(probe, None)  # client vanished: probe again
        b.record(b.allow(), False)
        self.assertEqual(b.OPEN, b.state)

    def test_retry_budget_and_backoff(self):
        budget = RetryBudget(fraction=0.5, reserve=1)
        self.assertEqual([True, False], [budget.withdraw(), budget.withdraw()])
        budget.deposit()
        budget.deposit()
        self.assertTrue(budget.withdraw())
        self.assertEqual(0.2, backoff(2, base=0.05, rng=lambda: 1.0))
        self.assertEqual(1.0, backoff(20, rng=lambda: 1.0))

    def test_keys(self):
        with tempfile.NamedTemporaryFile("w", suffix=".json") as f:
            json.dump({"alice": auth.digest("k1")}, f)
            f.flush()
            keys = auth.load_keys(f.name, "bob:k2")
        self.assertEqual("alice", auth.authenticate(keys, "Bearer k1"))
        self.assertEqual("bob", auth.authenticate(keys, "bearer k2"))
        self.assertIsNone(auth.authenticate(keys, None))
        with self.assertRaises(ValueError):
            auth.load_keys(inline="justakey")

    def test_config_from_env_and_flags(self):
        config, host, port = parse(["--max-queued", "3"], {"SERVEGUARD_MAX_IN_FLIGHT": "2",
                                                           "SERVEGUARD_MAX_PER_CLIENT": "1"})
        self.assertEqual((2, 3, 1, "127.0.0.1", 8080),
                         (config.max_in_flight, config.max_queued, config.max_per_client, host, port))

    def test_public_bind_requires_keys(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            parse(["--host", "0.0.0.0"], {})
        parse(["--host", "0.0.0.0"], {"SERVEGUARD_API_KEYS": "a:b"})
        parse(["--host", "0.0.0.0", "--allow-unauthenticated"], {})


class Extension(unittest.IsolatedAsyncioTestCase):
    async def test_admission_policy_is_pluggable(self):
        config, _, _ = parse(["--admission", "tests.test_units:RefuseLarge"], {})
        gateway = Gateway(config)
        async with gateway.admission.slot("a", 10):
            pass
        with self.assertRaises(Overloaded):
            gateway.admission.slot("a", 10_000)


class RefuseLarge(Admission):
    def slot(self, client="anonymous", tokens=0):
        if tokens > 100:
            raise Overloaded("too large")
        return super().slot(client, tokens)
