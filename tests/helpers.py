import asyncio
import unittest

from aiohttp import web
from aiohttp.test_utils import TestClient, TestServer

from serveguard.gateway import GATEWAY, create_app


async def _healthy(_):
    return web.Response()


class FakeUpstream:
    """An OpenAI-like server whose behaviour each test sets through `script`."""

    def __init__(self):
        self.seen, self.headers, self.cancelled = [], [], 0
        self.gate = asyncio.Event()
        self.gate.set()
        self.script = []  # per-request behaviours, consumed in order; then "ok"

    async def handle(self, request):
        self.seen.append(await request.json())
        self.headers.append(dict(request.headers))
        action = self.script.pop(0) if self.script else "ok"
        try:
            await self.gate.wait()
            if isinstance(action, int):
                return web.json_response({"error": action}, status=action)
            if action == "hang":
                await asyncio.sleep(30)
            if action in ("stream", "stall", "cut"):
                r = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
                await r.prepare(request)
                await r.write(b"data: 1\n\n")
                if action == "stall":
                    await asyncio.sleep(30)
                if action == "cut":
                    await asyncio.sleep(0.05)
                    request.transport.close()
                    return r
                await r.write(b"data: [DONE]\n\n")
                return r
            return web.json_response({"ok": True})
        except asyncio.CancelledError:
            self.cancelled += 1
            raise

    async def start(self):
        app = web.Application()
        app.add_routes([web.post("/v1/completions", self.handle),
                        web.post("/v1/chat/completions", self.handle),
                        web.get("/health", _healthy)])
        self.server = TestServer(app)
        await self.server.start_server()
        return str(self.server.make_url("")).rstrip("/")


class GatewayCase(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.fake = FakeUpstream()
        self.url = await self.fake.start()

    async def asyncTearDown(self):
        self.fake.gate.set()
        await self.fake.server.close()

    async def client(self, upstream=None, **kw):
        app = create_app(upstream or self.url, **kw)
        client = TestClient(TestServer(app))
        await client.start_server()
        client.gateway = app[GATEWAY]
        self.addAsyncCleanup(client.close)
        return client

    async def post(self, client, path="/v1/completions", key=None, **body):
        headers = {"Authorization": f"Bearer {key}"} if key else {}
        r = await client.post(path, json=body, headers=headers)
        await r.read()
        return r

    async def metrics(self, client):
        return await (await client.get("/metrics")).text()
