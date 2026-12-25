"""Metrics, W3C trace context and one structured log line per request. No request text."""
import json
import logging
import re
import secrets

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

log = logging.getLogger("serveguard")

BUCKETS = (.005, .01, .025, .05, .1, .25, .5, 1, 2.5, 5, 10, 20, 30, 60, 120)
_TRACEPARENT = re.compile(r"00-([0-9a-f]{32})-([0-9a-f]{16})-([0-9a-f]{2})")
_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")


class Metrics:
    def __init__(self):
        r = self.registry = CollectorRegistry()
        self.requests = Counter("sg_requests", "Requests by outcome", ["outcome"], registry=r)
        self.client_requests = Counter(
            "sg_client_requests", "Requests by client and outcome", ["client", "outcome"], registry=r)
        self.latency = Histogram(
            "sg_latency_seconds", "End-to-end latency of successful requests",
            buckets=BUCKETS, registry=r)
        self.ttfb = Histogram(
            "sg_first_byte_seconds", "Arrival to first upstream byte", buckets=BUCKETS, registry=r)
        self.queue = Histogram(
            "sg_queue_seconds", "Time waiting for an admission slot", buckets=BUCKETS, registry=r)
        self.retries = Counter("sg_retries", "Upstream retries", registry=r)
        self.pending = Gauge("sg_pending", "Running plus queued requests", registry=r)
        self.breaker = Gauge(
            "sg_breaker_state", "0 closed, 1 half-open, 2 open", registry=r)
        self.draining = Gauge("sg_draining", "1 while shutting down", registry=r)


class Trace:
    """Continue the caller's W3C trace if it sent a valid one, else start a new trace."""

    def __init__(self, headers):
        match = _TRACEPARENT.fullmatch(headers.get("traceparent", ""))
        if match and int(match[1], 16) and int(match[2], 16):
            self.trace_id, self.parent_id, self.flags = match[1], match[2], match[3]
        else:
            self.trace_id, self.parent_id, self.flags = secrets.token_hex(16), None, "01"
        self.span_id = secrets.token_hex(8)
        given = headers.get("X-Request-ID", "")
        self.request_id = given if _REQUEST_ID.fullmatch(given) else secrets.token_hex(16)

    def upstream_headers(self):
        return {"traceparent": f"00-{self.trace_id}-{self.span_id}-{self.flags}",
                "X-Request-ID": self.request_id}


def log_event(event, **fields):
    log.info(json.dumps({"event": event, **{k: v for k, v in fields.items() if v is not None}}))
