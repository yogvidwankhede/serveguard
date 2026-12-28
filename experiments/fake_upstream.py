"""A stand-in model server with a set latency and capacity, plus switchable faults.

It isolates the gateway: no model, no GPU. POST /fault {"mode": "ok"|"503"|"500"|"hang"|"cut"}.
"""
import argparse
import asyncio
import json

from aiohttp import web


def create(first_delay, chunk_delay, chunks, capacity):
    state = {"mode": "ok", "received": 0}
    slots = asyncio.Semaphore(capacity)

    async def completions(request):
        body = await request.json()
        state["received"] += 1
        mode = state["mode"]
        if mode in ("500", "503"):
            return web.json_response({"error": {"type": f"upstream {mode}"}}, status=int(mode))
        if mode == "hang":
            await asyncio.sleep(3600)
        async with slots:
            await asyncio.sleep(first_delay)
            if not body.get("stream"):
                await asyncio.sleep(chunk_delay * chunks)
                return web.json_response({"choices": [{"text": "x" * chunks}]})
            response = web.StreamResponse(headers={"Content-Type": "text/event-stream"})
            await response.prepare(request)
            event = f"data: {json.dumps({'choices': [{'text': 'x'}]})}\n\n".encode()
            for i in range(chunks):
                await response.write(event)
                if mode == "cut" and i == chunks // 2:
                    request.transport.close()
                    return response
                if chunk_delay:
                    await asyncio.sleep(chunk_delay)
            await response.write(b"data: [DONE]\n\n")
            return response

    async def health(_):
        return web.Response()

    async def fault(request):
        state["mode"] = (await request.json())["mode"]
        return web.json_response(state)

    async def stats(_):
        return web.json_response(state)

    app = web.Application()
    app.add_routes([web.post("/v1/completions", completions), web.post("/fault", fault),
                    web.get("/health", health), web.get("/stats", stats)])
    return app


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=8000)
    p.add_argument("--first-delay", type=float, default=0.05)
    p.add_argument("--chunk-delay", type=float, default=0.005)
    p.add_argument("--chunks", type=int, default=32)
    p.add_argument("--capacity", type=int, default=10000)
    a = p.parse_args()
    web.run_app(create(a.first_delay, a.chunk_delay, a.chunks, a.capacity), host=a.host,
                port=a.port, access_log=None, handler_cancellation=True, print=None)


if __name__ == "__main__":
    main()
