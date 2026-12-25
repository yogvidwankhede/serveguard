"""Gateway in front of an OpenAI-compatible server.

Request path: authenticate, validate and cap, rate limit, circuit breaker, admission,
upstream (with bounded retries), stream back.
"""
import asyncio
import hashlib
import hmac
import importlib
import json
import math
import secrets
import time

import aiohttp
from aiohttp import web
from prometheus_client import generate_latest

from . import auth
from .admission import Overloaded
from .config import Config
from .limits import BadRequest, enforce
from .ratelimit import RateLimiter
from .resilience import CircuitBreaker, RetryBudget, backoff
from .telemetry import Metrics, Trace, log_event

# Upstream says it did not take the request, so sending it again cannot duplicate work.
RETRYABLE_STATUS = {502, 503}
FAILURE_STATUS = {500, 502, 503, 504}


class Rejected(Exception):
    def __init__(self, status, outcome, message, retry_after=None):
        super().__init__(message)
        self.status, self.outcome, self.retry_after = status, outcome, retry_after


class ClientGone(Exception):
    """Writing to the client failed."""


class Gateway:
    def __init__(self, config):
        self.cfg = config
        self.metrics = Metrics()
        module, _, name = config.admission.partition(":")
        self.admission = getattr(importlib.import_module(module), name).from_config(config)
        self.limiter = RateLimiter(config.requests_per_s, config.request_burst,
                                   config.tokens_per_min)
        self.breaker = CircuitBreaker(config.breaker_window, config.breaker_min_volume,
                                      config.breaker_ratio, config.breaker_cooldown)
        self.budget = RetryBudget()
        self.salt_secret = (config.cache_salt_secret or secrets.token_hex(32)).encode()
        self.draining = False  # refusing new work
        self.unready = False  # failing /readyz, still serving
        self.session = None
        self.metrics.pending.set_function(lambda: self.admission.pending)
        self.metrics.breaker.set_function(lambda: self.breaker.state)
        self.metrics.draining.set_function(lambda: float(self.unready))

    # -- request path -----------------------------------------------------------------

    async def completions(self, request):
        arrived = time.monotonic()
        trace = Trace(request.headers)
        record = {"client": None, "outcome": "internal_error", "status": 500, "attempts": 0,
                  "tokens": None, "queue_ms": None, "ttfb_ms": None}
        response = web.StreamResponse()
        try:
            await self._handle(request, response, trace, record, arrived)
        except Rejected as e:
            record.update(outcome=e.outcome, status=e.status)
            headers = {"X-Request-ID": trace.request_id}
            if e.retry_after is not None:
                headers["Retry-After"] = str(max(1, math.ceil(e.retry_after)))
            if e.status == 401:
                headers["WWW-Authenticate"] = "Bearer"
            response = web.json_response(
                {"error": {"message": str(e), "type": e.outcome}}, status=e.status, headers=headers)
        except (asyncio.CancelledError, ClientGone):
            # Leaving the upstream context closes that connection, which aborts generation.
            record.update(outcome="client_cancelled", status=499)
            raise
        except web.HTTPException as e:  # e.g. body larger than max_body
            record.update(outcome="bad_request", status=e.status)
            raise
        finally:
            self._finish(trace, record, arrived)
        return response

    def _finish(self, trace, record, arrived):
        total = time.monotonic() - arrived
        self.metrics.requests.labels(record["outcome"]).inc()
        if record["client"]:
            self.metrics.client_requests.labels(record["client"], record["outcome"]).inc()
        if record["outcome"] == "ok":
            self.metrics.latency.observe(total)
        log_event("request", request_id=trace.request_id, trace_id=trace.trace_id,
                  span_id=trace.span_id, parent_id=trace.parent_id,
                  total_ms=round(total * 1000, 1), **record)

    async def _handle(self, request, response, trace, record, arrived):
        cfg = self.cfg
        client = "anonymous"
        if cfg.keys:
            client = auth.authenticate(cfg.keys, request.headers.get("Authorization"))
            if client is None:
                raise Rejected(401, "unauthorized", "missing or unknown API key")
        record["client"] = client
        if self.draining:
            raise Rejected(503, "draining", "gateway is shutting down", retry_after=1)

        try:
            async with asyncio.timeout(cfg.total_timeout):
                raw = await request.read()
        except TimeoutError:
            raise Rejected(408, "slow_request", "request body did not arrive in time") from None
        try:
            body = json.loads(raw)
            chat = request.path.endswith("/chat/completions")
            tokens = enforce(body, chat, cfg.max_tokens_cap, cfg.max_choices)
        except BadRequest as e:
            raise Rejected(400, "bad_request", str(e)) from None
        except (ValueError, RecursionError):
            raise Rejected(400, "bad_request", "body is not valid JSON") from None
        record["tokens"] = tokens
        if cfg.isolate_prefix_cache:
            body["cache_salt"] = hmac.new(self.salt_secret, client.encode(), hashlib.sha256).hexdigest()

        wait, which = self.limiter.take(client, tokens)
        if wait:
            if math.isinf(wait):
                raise Rejected(400, "bad_request", "request exceeds the per-minute token budget")
            raise Rejected(429, "rate_limited", f"{which} rate limit exceeded", retry_after=wait)

        permit = self.breaker.allow()
        if permit is None:
            self.limiter.refund(client, tokens)
            raise Rejected(503, "circuit_open", "model server is failing; not forwarding",
                           retry_after=self.breaker.retry_after())
        healthy = None  # what this request says about the upstream
        try:
            queued = time.monotonic()
            async with self.admission.slot(client, tokens):
                waited = time.monotonic() - queued
                self.metrics.queue.observe(waited)
                record["queue_ms"] = round(waited * 1000, 1)
                remaining = cfg.total_timeout - (time.monotonic() - arrived)
                async with asyncio.timeout(max(0.0, remaining)) as deadline:
                    upstream = await self._send(request.path, body, trace, record)
                    async with upstream:
                        healthy = upstream.status not in FAILURE_STATUS
                        await self._relay(upstream, request, response, trace, record, arrived)
        except Overloaded as e:
            self.limiter.refund(client, tokens)
            raise Rejected(429, "shed", str(e), retry_after=1) from None
        except (TimeoutError, aiohttp.ClientError) as e:
            healthy = False
            timed_out = isinstance(e, TimeoutError)
            log_event("upstream_error", request_id=trace.request_id, error=type(e).__name__)
            # The request's own deadline expiring while queued, or mid-stream behind a slow
            # reader, says nothing about the model server.
            if timed_out and deadline.expired() and (record["attempts"] == 0 or response.prepared):
                healthy = None
            if response.prepared:
                # Status is already sent; cut the connection so the client sees truncation.
                record.update(outcome="broken_stream", status=response.status)
                if request.transport:
                    request.transport.close()
                return
            if timed_out:
                raise Rejected(504, "upstream_timeout", "model server timed out") from None
            raise Rejected(502, "upstream_error", "model server failed") from None
        finally:
            self.breaker.record(permit, healthy)

    async def _send(self, path, body, trace, record):
        """Return the upstream response once headers arrive, retrying only safe failures."""
        cfg = self.cfg
        headers = trace.upstream_headers()
        if cfg.upstream_api_key:
            headers["Authorization"] = f"Bearer {cfg.upstream_api_key}"
        stream = body.get("stream") is True
        # Headers of a non-streaming reply arrive only after generation, so no first-byte limit.
        timeout = aiohttp.ClientTimeout(
            total=None, sock_connect=cfg.connect_timeout, sock_read=cfg.idle_timeout if stream else None)
        self.budget.deposit()
        attempt = 0
        while True:
            record["attempts"] = attempt + 1
            try:
                async with asyncio.timeout(cfg.first_byte_timeout if stream else None):
                    up = await self.session.post(
                        cfg.upstream + path, json=body, headers=headers, timeout=timeout,
                        allow_redirects=False)
            except aiohttp.ClientConnectorError:
                if not self._may_retry(attempt):
                    raise
            else:
                if up.status not in RETRYABLE_STATUS or not self._may_retry(attempt):
                    return up
                up.close()
            await asyncio.sleep(backoff(attempt))
            attempt += 1

    def _may_retry(self, attempt):
        if attempt >= self.cfg.max_retries or not self.budget.withdraw():
            return False
        self.metrics.retries.inc()
        return True

    async def _relay(self, upstream, request, response, trace, record, arrived):
        response.set_status(upstream.status)
        response.content_type = upstream.content_type
        response.headers["X-Request-ID"] = trace.request_id
        async for chunk in upstream.content.iter_any():
            if not response.prepared:
                first = time.monotonic() - arrived
                self.metrics.ttfb.observe(first)
                record["ttfb_ms"] = round(first * 1000, 1)
            await self._write(response, request, chunk)
        await self._write(response, request, None)
        record.update(outcome="ok" if upstream.status < 400 else "upstream_status",
                      status=upstream.status)

    async def _write(self, response, request, chunk):
        try:
            if not response.prepared:
                await response.prepare(request)
            if chunk is None:
                await response.write_eof()
            else:
                await response.write(chunk)
        except (ConnectionError, RuntimeError) as e:
            raise ClientGone from e

    # -- operations -------------------------------------------------------------------

    async def health(self, _):
        return web.json_response({"status": "ok"})

    async def ready(self, _):
        status = 503
        if not self.unready:
            try:
                async with self.session.get(self.cfg.upstream + "/health",
                                            timeout=aiohttp.ClientTimeout(total=3)) as up:
                    status = 200 if up.status == 200 else 503
            except (aiohttp.ClientError, TimeoutError):
                pass
        return web.json_response({"ready": status == 200}, status=status)

    async def expose_metrics(self, _):
        return web.Response(body=generate_latest(self.metrics.registry), content_type="text/plain")

    async def drain(self):
        """Fail readiness, keep serving for drain_delay, refuse new work, wait for the rest."""
        self.unready = True
        log_event("drain_start", pending=self.admission.pending)
        await asyncio.sleep(self.cfg.drain_delay)
        self.draining = True
        end = time.monotonic() + self.cfg.drain_timeout
        while self.admission.pending and time.monotonic() < end:  # noqa: ASYNC110 (tiny poll)
            await asyncio.sleep(0.05)
        log_event("drain_done", abandoned=self.admission.pending)

    async def client_context(self, _):
        self.session = aiohttp.ClientSession(
            connector=aiohttp.TCPConnector(limit=self.cfg.max_in_flight))
        yield
        await self.session.close()


GATEWAY = web.AppKey("gateway", Gateway)


def create_app(upstream=None, config=None, **overrides):
    config = config or Config(**({"upstream": upstream} if upstream else {}), **overrides)
    gateway = Gateway(config)
    app = web.Application(client_max_size=config.max_body)
    app[GATEWAY] = gateway
    app.cleanup_ctx.append(gateway.client_context)
    app.add_routes([web.post("/v1/chat/completions", gateway.completions),
                    web.post("/v1/completions", gateway.completions),
                    web.get("/healthz", gateway.health), web.get("/readyz", gateway.ready),
                    web.get("/metrics", gateway.expose_metrics)])
    return app
