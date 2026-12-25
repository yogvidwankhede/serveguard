import asyncio
import unittest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from serveguard.gateway import create_app


class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.seen, self.gate = [], asyncio.Event()
        self.gate.set()

        async def upstream(request):
            self.seen.append(await request.json())
            await self.gate.wait()
            return web.json_response({"ok": True})

        fake = web.Application()
        fake.add_routes([web.post("/v1/completions", upstream)])
        self.upstream = TestServer(fake)
        await self.upstream.start_server()

    async def client(self, **kw):
        url = str(self.upstream.make_url("")).rstrip("/")
        client = TestClient(TestServer(create_app(url, **kw)))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        return client

    async def asyncTearDown(self):
        self.gate.set()
        await self.upstream.close()

    async def test_forwards_and_caps_max_tokens(self):
        c = await self.client(max_tokens_cap=50)
        r = await c.post("/v1/completions", json={"prompt": "x", "max_tokens": 9999})
        self.assertEqual((200, {"ok": True}), (r.status, await r.json()))
        self.assertEqual(50, self.seen[0]["max_tokens"])

    async def test_sheds_load_when_full(self):
        c = await self.client(max_in_flight=1, max_queued=1)
        self.gate.clear()
        waiting = [asyncio.create_task(c.post("/v1/completions", json={})) for _ in range(2)]
        await asyncio.sleep(0.2)
        r = await c.post("/v1/completions", json={})
        self.assertEqual((429, "1"), (r.status, r.headers["Retry-After"]))
        self.gate.set()
        self.assertEqual([200, 200], [x.status for x in await asyncio.gather(*waiting)])
        self.assertIn('sg_requests_total{outcome="shed"} 1.0', await (await c.get("/metrics")).text())

    async def test_rejects_bad_body(self):
        c = await self.client()
        self.assertEqual(400, (await c.post("/v1/completions", data="not json")).status)

    async def test_unreachable_upstream_is_502_and_not_ready(self):
        client = TestClient(TestServer(create_app("http://127.0.0.1:9")))
        await client.start_server()
        self.addAsyncCleanup(client.close)
        self.assertEqual(502, (await client.post("/v1/completions", json={})).status)
        self.assertEqual(503, (await client.get("/readyz")).status)


if __name__ == "__main__":
    unittest.main()
