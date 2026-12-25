"""Run the real entry point: signals and disconnects behave differently from the test server."""
import asyncio
import os
import signal
import socket
import sys

import aiohttp

from .helpers import GatewayCase


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Process(GatewayCase):
    async def start(self, *flags):
        port = free_port()
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-m", "serveguard", "--upstream", self.url, "--port", str(port), *flags,
            stderr=asyncio.subprocess.DEVNULL,
            env={k: v for k, v in os.environ.items() if not k.startswith("SERVEGUARD_")})

        async def stop():
            if process.returncode is None:
                process.kill()
                await process.wait()

        self.addAsyncCleanup(stop)
        url = f"http://127.0.0.1:{port}"
        session = aiohttp.ClientSession()
        self.addAsyncCleanup(session.close)
        for _ in range(100):
            try:
                async with session.get(url + "/healthz"):
                    return process, session, url
            except aiohttp.ClientError:
                await asyncio.sleep(0.05)
        self.fail("gateway did not start")

    async def test_sigterm_drains_the_running_request(self):
        process, session, url = await self.start("--drain-delay", "0.1")
        self.fake.gate.clear()

        async def call():
            async with session.post(url + "/v1/completions", json={}) as r:
                return r.status, await r.json()

        running = asyncio.create_task(call())
        await asyncio.sleep(0.3)
        process.send_signal(signal.SIGTERM)
        await asyncio.sleep(0.5)
        self.assertIsNone(process.returncode, "exited with a request still running")
        self.fake.gate.set()
        self.assertEqual((200, {"ok": True}), await running)
        self.assertEqual(0, await asyncio.wait_for(process.wait(), 10))

    async def test_disconnect_aborts_upstream_in_production_server(self):
        _, session, url = await self.start()
        self.fake.script = ["hang"]
        with self.assertRaises(TimeoutError):
            async with session.post(url + "/v1/completions", json={},
                                    timeout=aiohttp.ClientTimeout(total=0.5)):
                pass
        await asyncio.sleep(0.5)
        self.assertEqual(1, self.fake.cancelled)
