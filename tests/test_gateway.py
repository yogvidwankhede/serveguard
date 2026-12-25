import asyncio
import json

import aiohttp

from serveguard import auth

from .helpers import GatewayCase

KEYS = {"alice": auth.digest("ka"), "bob": auth.digest("kb")}
CHAT = "/v1/chat/completions"


class Limits(GatewayCase):
    async def test_forwards_and_caps_max_tokens(self):
        c = await self.client(max_tokens_cap=50)
        r = await self.post(c, prompt="x", max_tokens=9999)
        self.assertEqual((200, {"ok": True}), (r.status, await r.json()))
        self.assertEqual(50, self.fake.seen[0]["max_tokens"])

    async def test_max_completion_tokens_cannot_bypass_cap(self):
        c = await self.client(max_tokens_cap=50)
        await self.post(c, CHAT, max_completion_tokens=100000, max_tokens=7, messages=[])
        self.assertEqual(50, self.fake.seen[0]["max_completion_tokens"])
        self.assertNotIn("max_tokens", self.fake.seen[0])

    async def test_multipliers_are_bounded(self):
        c = await self.client(max_choices=2)
        for body in ({"n": 64}, {"best_of": 3}, {"prompt": ["a", "b", "c"]},
                     {"prompt": [[1], [2], [3]]}, {"prompt": ["a", "b"], "n": 2}):
            self.assertEqual(400, (await self.post(c, **body)).status, body)
        self.assertEqual(200, (await self.post(c, prompt=[1, 2, 3, 4], n=2)).status)

    async def test_bad_bodies_are_400_not_500(self):
        c = await self.client()
        for raw in ("not json", "[1]", '{"max_tokens": 1e999}', '{"max_tokens": -1}',
                    '{"max_tokens": "9"}', '{"n": true}', "[" * 100000):
            r = await c.post("/v1/completions", data=raw)
            self.assertEqual(400, r.status, raw[:30])

    async def test_body_size_cap(self):
        c = await self.client(max_body=100)
        self.assertEqual(413, (await c.post("/v1/completions", data="x" * 1000)).status)
        self.assertIn('outcome="bad_request"', await self.metrics(c))


class Security(GatewayCase):
    async def test_requires_a_known_key(self):
        c = await self.client(keys=KEYS)
        for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "ka"}):
            r = await c.post("/v1/completions", json={}, headers=headers)
            self.assertEqual((401, "Bearer"), (r.status, r.headers["WWW-Authenticate"]))
        self.assertEqual(200, (await self.post(c, key="ka")).status)
        self.assertEqual(1, len(self.fake.seen))

    async def test_client_key_is_not_forwarded_and_upstream_key_is(self):
        c = await self.client(keys=KEYS, upstream_api_key="server-secret")
        await self.post(c, key="ka")
        self.assertEqual("Bearer server-secret", self.fake.headers[0]["Authorization"])

    async def test_prefix_cache_is_salted_per_client_and_cannot_be_chosen(self):
        c = await self.client(keys=KEYS)
        for key in ("ka", "ka", "kb"):
            await self.post(c, key=key, cache_salt="chosen-by-client")
        a1, a2, b = (body["cache_salt"] for body in self.fake.seen)
        self.assertEqual(a1, a2)
        self.assertNotEqual(a1, b)
        self.assertNotIn("chosen-by-client", (a1, b))

    async def test_sharing_the_cache_is_opt_in(self):
        c = await self.client(isolate_prefix_cache=False)
        await self.post(c)
        self.assertNotIn("cache_salt", self.fake.seen[0])


class Capacity(GatewayCase):
    async def fill(self, client, n, **kw):
        self.fake.gate.clear()
        tasks = [asyncio.create_task(self.post(client, **kw)) for _ in range(n)]
        await asyncio.sleep(0.2)
        return tasks

    async def test_sheds_load_when_full(self):
        c = await self.client(max_in_flight=1, max_queued=1)
        waiting = await self.fill(c, 2)
        r = await self.post(c)
        self.assertEqual((429, "1"), (r.status, r.headers["Retry-After"]))
        self.fake.gate.set()
        self.assertEqual([200, 200], [x.status for x in await asyncio.gather(*waiting)])
        self.assertIn('sg_requests_total{outcome="shed"} 1.0', await self.metrics(c))

    async def test_one_client_cannot_take_every_slot(self):
        c = await self.client(keys=KEYS, max_in_flight=4, max_per_client=1)
        waiting = await self.fill(c, 1, key="ka")
        self.assertEqual(429, (await self.post(c, key="ka")).status)
        waiting += await self.fill(c, 1, key="kb")
        self.fake.gate.set()
        self.assertEqual([200, 200], [x.status for x in await asyncio.gather(*waiting)])

    async def test_queue_timeout_frees_the_place(self):
        c = await self.client(max_in_flight=1, queue_timeout=0.1)
        first = await self.fill(c, 1)
        self.assertEqual(429, (await self.post(c)).status)
        self.assertEqual(1, c.gateway.admission.pending)
        self.fake.gate.set()
        await asyncio.gather(*first)

    async def test_request_rate_limit_is_per_client(self):
        c = await self.client(keys=KEYS, requests_per_s=0.01, request_burst=2)
        self.assertEqual([200, 200, 429], [(await self.post(c, key="ka")).status for _ in range(3)])
        self.assertEqual(200, (await self.post(c, key="kb")).status)

    async def test_token_budget(self):
        c = await self.client(tokens_per_min=100)
        self.assertEqual(200, (await self.post(c, max_tokens=80)).status)
        r = await self.post(c, max_tokens=80)
        self.assertEqual(429, r.status)
        self.assertGreater(int(r.headers["Retry-After"]), 1)
        self.assertEqual(400, (await self.post(c, max_tokens=101)).status)

    async def test_shed_requests_are_not_charged(self):
        c = await self.client(max_in_flight=1, max_queued=0, tokens_per_min=200)
        first = await self.fill(c, 1, max_tokens=100)
        self.assertEqual(429, (await self.post(c, max_tokens=100)).status)
        self.fake.gate.set()
        await asyncio.gather(*first)
        self.assertEqual(200, (await self.post(c, max_tokens=100)).status)


class Resilience(GatewayCase):
    async def test_retries_503_then_succeeds(self):
        self.fake.script = [503, 502]
        c = await self.client()
        self.assertEqual(200, (await self.post(c)).status)
        self.assertEqual(3, len(self.fake.seen))
        self.assertIn("sg_retries_total 2.0", await self.metrics(c))

    async def test_does_not_retry_500_or_400(self):
        for status in (500, 400):
            self.fake.seen.clear()
            self.fake.script = [status]
            c = await self.client()
            self.assertEqual(status, (await self.post(c)).status)
            self.assertEqual(1, len(self.fake.seen))

    async def test_retry_budget_bounds_amplification(self):
        self.fake.script = [503] * 1000
        c = await self.client(breaker_min_volume=1000, breaker_window=1000)
        for _ in range(40):
            await self.post(c)
        # 40 first attempts plus the reserve of 10 plus 10% of 40
        self.assertLessEqual(len(self.fake.seen), 40 + 10 + 4)

    async def test_breaker_opens_fails_fast_and_recovers(self):
        self.fake.script = [500] * 4
        c = await self.client(breaker_window=4, breaker_min_volume=4, breaker_cooldown=0.2)
        for _ in range(4):
            await self.post(c)
        r = await self.post(c)
        self.assertEqual((503, "circuit_open"), (r.status, (await r.json())["error"]["type"]))
        self.assertEqual(4, len(self.fake.seen))
        self.assertIn("sg_breaker_state 2.0", await self.metrics(c))
        await asyncio.sleep(0.25)
        self.assertEqual(200, (await self.post(c)).status)
        self.assertIn("sg_breaker_state 0.0", await self.metrics(c))

    async def test_first_byte_timeout(self):
        self.fake.script = ["hang"]
        c = await self.client(first_byte_timeout=0.2)
        self.assertEqual(504, (await self.post(c, stream=True)).status)
        self.assertEqual(1, len(self.fake.seen), "a timeout must not be retried")

    async def test_total_deadline_for_non_streaming(self):
        self.fake.script = ["hang"]
        c = await self.client(first_byte_timeout=0.05, total_timeout=0.3)
        started = asyncio.get_running_loop().time()
        self.assertEqual(504, (await self.post(c)).status)
        self.assertGreaterEqual(asyncio.get_running_loop().time() - started, 0.25)

    async def test_idle_and_cut_streams_are_visibly_truncated(self):
        for action in ("stall", "cut"):
            self.fake.script = [action]
            c = await self.client(idle_timeout=0.2)
            r = await c.post("/v1/completions", json={"stream": True})
            self.assertEqual(200, r.status)
            with self.assertRaises(aiohttp.ClientPayloadError, msg=action):
                await r.read()
            await asyncio.sleep(0.05)
            self.assertIn('outcome="broken_stream"', await self.metrics(c), action)

    async def test_unreachable_upstream_is_502_and_not_ready(self):
        c = await self.client("http://127.0.0.1:9")
        self.assertEqual(502, (await self.post(c)).status)
        self.assertEqual(503, (await c.get("/readyz")).status)
        self.assertIn("sg_retries_total 2.0", await self.metrics(c))

    async def test_client_disconnect_cancels_upstream(self):
        self.fake.script = ["hang"]
        c = await self.client(breaker_min_volume=1, breaker_window=1)
        with self.assertRaises(TimeoutError):
            await asyncio.wait_for(self.post(c), 0.3)
        await asyncio.sleep(0.3)
        self.assertEqual(1, self.fake.cancelled)
        self.assertEqual(0, c.gateway.admission.pending)
        self.assertIn('outcome="client_cancelled"', await self.metrics(c))
        self.assertEqual(0, c.gateway.breaker.state, "a client leaving is not an upstream fault")


class Observability(GatewayCase):
    async def test_trace_context_is_propagated(self):
        c = await self.client()
        parent = f"00-{'a' * 32}-{'b' * 16}-01"
        with self.assertLogs("serveguard", "INFO") as logs:
            r = await c.post("/v1/completions", json={"prompt": "SECRET"},
                             headers={"traceparent": parent, "X-Request-ID": "req-1"})
            await r.read()
            await asyncio.sleep(0.05)
        sent = self.fake.headers[0]["traceparent"].split("-")
        self.assertEqual("a" * 32, sent[1])
        self.assertNotEqual("b" * 16, sent[2])
        self.assertEqual("req-1", r.headers["X-Request-ID"])
        line = json.loads(logs.records[-1].getMessage())
        self.assertEqual(("ok", "a" * 32, "b" * 16, 1),
                         (line["outcome"], line["trace_id"], line["parent_id"], line["attempts"]))
        self.assertNotIn("SECRET", "".join(logs.output))

    async def test_invalid_trace_headers_are_replaced(self):
        c = await self.client()
        r = await c.post("/v1/completions", json={},
                         headers={"traceparent": "garbage", "X-Request-ID": "bad id\t{}"})
        self.assertNotEqual("bad id\t{}", r.headers["X-Request-ID"])
        self.assertRegex(self.fake.headers[0]["traceparent"], r"^00-[0-9a-f]{32}-[0-9a-f]{16}-01$")


class Drain(GatewayCase):
    async def test_drain_finishes_running_work_and_refuses_new(self):
        c = await self.client(drain_delay=0.2)
        self.fake.gate.clear()
        running = asyncio.create_task(self.post(c))
        await asyncio.sleep(0.1)
        drain = asyncio.create_task(c.gateway.drain())
        await asyncio.sleep(0.05)
        self.assertEqual(503, (await c.get("/readyz")).status)
        during_delay = asyncio.create_task(self.post(c))
        await asyncio.sleep(0.3)
        self.assertEqual(503, (await self.post(c)).status)
        self.assertFalse(drain.done())
        self.fake.gate.set()
        self.assertEqual([200, 200], [x.status for x in await asyncio.gather(running, during_delay)])
        await asyncio.wait_for(drain, 1)


class SlowClient(GatewayCase):
    async def test_trickled_body_hits_the_deadline(self):
        c = await self.client(total_timeout=0.3)

        async def trickle():
            yield b"{"
            await asyncio.sleep(2)
            yield b"}"

        r = await asyncio.wait_for(c.post("/v1/completions", data=trickle()), 1.5)
        self.assertEqual(408, r.status)
        self.assertEqual([], self.fake.seen)
