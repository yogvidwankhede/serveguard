"""Gateway in front of an OpenAI-compatible server: admission, limits, metrics, streaming."""
import argparse
import json
import logging
import time

import aiohttp
from aiohttp import web
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, generate_latest

from .admission import Admission, Overloaded

log = logging.getLogger("serveguard")


def create_app(upstream, max_in_flight=16, max_queued=32, queue_timeout=10.0,
               request_timeout=120.0, max_tokens_cap=1024, max_body=256 * 1024):
    registry = CollectorRegistry()
    requests = Counter("sg_requests", "Requests by outcome", ["outcome"], registry=registry)
    latency = Histogram("sg_latency_seconds", "End-to-end latency", registry=registry)
    ttfb = Histogram("sg_first_byte_seconds", "Time to first upstream byte", registry=registry)
    pending = Gauge("sg_pending", "Running plus queued requests", registry=registry)
    admission = Admission(max_in_flight, max_queued, queue_timeout)
    pending.set_function(lambda: admission.pending)

    def error(status, outcome, message, headers=None):
        requests.labels(outcome).inc()
        return web.json_response({"error": {"message": message, "type": outcome}},
                                 status=status, headers=headers)

    async def completions(request):
        try:
            body = await request.json()
            if not isinstance(body, dict):
                raise ValueError
            body["max_tokens"] = min(int(body.get("max_tokens") or max_tokens_cap), max_tokens_cap)
        except (ValueError, TypeError):
            return error(400, "bad_request", "body must be a JSON object with an integer max_tokens")
        start = time.monotonic()
        response = None
        try:
            async with admission:
                async with request.app["client"].post(upstream + request.path, json=body) as up:
                    response = web.StreamResponse(status=up.status)
                    response.content_type = up.content_type
                    first = True
                    async for chunk in up.content.iter_any():
                        if first:
                            ttfb.observe(time.monotonic() - start)
                            await response.prepare(request)
                            first = False
                        await response.write(chunk)
                    if first:
                        await response.prepare(request)
                    await response.write_eof()
        except Overloaded as e:
            return error(429, "shed", str(e), {"Retry-After": "1"})
        except (aiohttp.ClientError, TimeoutError) as e:
            log.warning(json.dumps({"event": "upstream_error", "error": type(e).__name__}))
            if response is not None and response.prepared:
                requests.labels("broken_stream").inc()
                raise
            return error(502, "upstream_error", "upstream failed")
        latency.observe(time.monotonic() - start)
        requests.labels("ok" if response.status < 400 else "upstream_status").inc()
        return response  # request text is never logged

    async def health(_):
        return web.json_response({"status": "ok"})

    async def ready(request):
        try:
            async with request.app["client"].get(upstream + "/health",
                                                 timeout=aiohttp.ClientTimeout(total=3)) as up:
                status = 200 if up.status == 200 else 503
        except (aiohttp.ClientError, TimeoutError):
            status = 503
        return web.json_response({"ready": status == 200}, status=status)

    async def metrics(_):
        return web.Response(body=generate_latest(registry), content_type="text/plain")

    async def client_context(app):
        app["client"] = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=request_timeout),
            connector=aiohttp.TCPConnector(limit=max_in_flight))
        yield
        await app["client"].close()

    app = web.Application(client_max_size=max_body)
    app.cleanup_ctx.append(client_context)
    app.add_routes([web.post("/v1/chat/completions", completions),
                    web.post("/v1/completions", completions),
                    web.get("/healthz", health), web.get("/readyz", ready),
                    web.get("/metrics", metrics)])
    return app


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--upstream", default="http://127.0.0.1:8000")
    p.add_argument("--port", type=int, default=8080)
    p.add_argument("--max-in-flight", type=int, default=16)
    p.add_argument("--max-queued", type=int, default=32)
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    web.run_app(create_app(a.upstream, a.max_in_flight, a.max_queued), host="127.0.0.1", port=a.port)


if __name__ == "__main__":
    main()
