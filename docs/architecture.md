# Architecture

One asyncio process between clients and an OpenAI-compatible model server (built against vLLM).
It holds no durable state.

```
client ──> authenticate ──> validate + cap ──> rate limit ──> circuit breaker ──> admission ──> vLLM
              401              400 / 413          429              503              429
                                                                        retries (connect error, 502, 503)
```

Cheap checks come first, so a rejected request costs the model nothing. A request refused by
the breaker or by admission is not charged against its rate limit.

| Module | Responsibility |
|---|---|
| `gateway.py` | request path, retries, streaming, drain, probes |
| `admission.py` | global and per-client concurrency with a bounded queue |
| `limits.py` | request validation and output-token bound |
| `ratelimit.py` | per-client token buckets |
| `resilience.py` | circuit breaker, retry budget, backoff |
| `auth.py` | API keys |
| `telemetry.py` | metrics, W3C trace context, structured logs |

## Decisions and alternatives

**Refuse rather than buffer.** A model server batches what it is given and queues the rest
without bound; under overload every request gets slow. The gateway bounds running and waiting
requests and returns 429 with `Retry-After`. The alternative, an unbounded queue, turns
overload into timeouts after the work has been paid for. See the load curves in the README.

**Cap work, not one field.** `max_tokens` is only one way to ask for work.
`max_completion_tokens` overrides it on chat requests, and `n`, `best_of` and list prompts
multiply it. All are bounded together.

**Retry only when nothing ran.** Retries cover a refused connection, 502 and 503, before any
byte reaches the client. Timeouts, 500 and broken streams are not retried: the model may have
done the work. A 502 from a proxy between gateway and model could also follow real work; if
you have such a proxy, set `--max-retries 0`. A retry budget limits retries to about 10% extra
load plus a small reserve, so a sick server is not hit harder.

**Breaker on failure ratio.** It opens when half of the last 20 outcomes failed (at least 10),
then allows one probe after the cooldown. A consecutive-failure count was rejected because,
with concurrent requests, partial failure rarely produces a long enough run. The cost: for up
to one cooldown after the model recovers, requests are still refused.

**Cancel on disconnect.** aiohttp's `run_app` does not cancel a handler when its client goes
away, so the entry point builds its own runner with `handler_cancellation=True`. Closing the
upstream connection makes vLLM abort the generation.

**Per-client prefix cache salt.** vLLM's prefix cache is shared by everyone, so a fast first
token reveals that someone recently sent the same prefix
([Gu et al., ICML 2025](https://arxiv.org/abs/2502.07776)). The gateway sets vLLM's
[`cache_salt`](https://docs.vllm.ai/en/v0.14.1/design/prefix_caching/) to an HMAC of the
client name, overwriting anything the client sent. The price is that clients no longer share
cached system prompts; `--share-prefix-cache` turns it off for a single trust domain.

**State in memory.** Rate limits, the breaker and the retry budget are per process. N replicas
allow up to N times the configured rate. Shared state (Redis or similar) would add a
dependency and a failure mode for a gateway this size.

## Timeouts

| Setting | Default | Applies to |
|---|---|---|
| `connect-timeout` | 5 s | opening the upstream connection |
| `queue-timeout` | 10 s | waiting for an admission slot |
| `first-byte-timeout` | 30 s | streaming requests, until response headers |
| `idle-timeout` | 30 s | streaming requests, silence between chunks |
| `total-timeout` | 120 s | everything, from arrival |

Non-streaming responses send headers only after generation finishes, so only the total
deadline bounds them.

## Threat model and what is not covered

Covered: unauthenticated use, one client exhausting capacity, requests that ask for unbounded
work, prefix-cache timing across clients, request text in logs, client keys leaking upstream.

Not covered:

- **TLS.** Terminate it in front of the gateway.
- **Slow readers.** A client that reads its stream slowly holds its slot until the total
  deadline. `--max-per-client` limits the damage.
- **Unauthenticated floods** are answered cheaply with 401 but not rate limited.
- **`/metrics`, `/healthz`, `/readyz`** need no key, and metrics name the clients. Do not
  expose them publicly.
- **Expensive parameters** other than those above (for example complex structured-output
  grammars) pass through.
- **Direct access to the model server** bypasses all of this. Bind it to a private network and
  set its own API key (`SERVEGUARD_UPSTREAM_API_KEY`).

## Observability

One JSON line per request with request ID, W3C trace and span IDs, client, outcome, status,
attempts, requested tokens, queue, first-byte and total times. Prompts and completions are
never logged. `traceparent` is continued or created and forwarded upstream. The gateway does
not export spans itself; there is no OpenTelemetry SDK dependency.

## Prior art

Nothing here is new technique: admission control, token buckets, circuit breakers
(Nygard, *Release It!*), retry budgets (Finagle, the Google SRE book) and cache salting are
all established. LiteLLM, the vLLM production stack router and Envoy AI Gateway do much more.
This project is a small, readable implementation with measurements of each mechanism.
