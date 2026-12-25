# serveguard

A gateway for an OpenAI-compatible model server (built against vLLM), plus measurements of what
serving choices change.

- API keys, per-client rate and token limits, bounded concurrency and queue (429 with `Retry-After`).
- Caps on everything that multiplies work: `max_tokens`, `max_completion_tokens`, `n`, `best_of`, batches.
- Timeouts, budgeted retries, circuit breaker, cancel on disconnect, graceful drain.
- Per-client prefix-cache salt, W3C trace context, structured logs, Prometheus `/metrics`.
- Request text is never logged. Non-root Docker image.

## Results
Qwen3-0.6B on vLLM 0.35.0 with the vllm-metal plugin, Apple M4 Max. Medians of 3 runs,
32 requests each, about 600 words of prompt, 32 output tokens.

**Prefix caching, shared prompt prefix**

| Concurrency | Requests/s, cache off → on | p50 time to first token, off → on |
|---|---|---|
| 1 | 3.8 → 4.6 | 79 ms → 26 ms |
| 4 | 8.6 → 16.7 | 268 ms → 44 ms |
| 16 | 11.3 → 34.0 | 598 ms → 93 ms |

With unique prefixes, caching made no meaningful difference, apart from noisier numbers at
concurrency 16.

**4-bit weights change answers.** On 200 two-digit additions, the BF16 model answered all
correctly and the 4-bit model (mlx-community) 89%: 22 answers lost, none gained.

**Overload.** With 8 in flight and 8 queued, a burst of 64 requests gave 16 successes and 48
refusals; the slowest refusal took 6 ms.

## Run
    vllm serve Qwen/Qwen3-0.6B --served-model-name qwen --port 8000
    python -m serveguard --upstream http://127.0.0.1:8000

With no keys it listens on loopback only. See [docs/runbook.md](docs/runbook.md) and
[docs/architecture.md](docs/architecture.md).

## Limits
One machine and a very small model; Apple Silicon numbers do not predict data-center GPUs.
The results above call vLLM directly, so they do not include gateway overhead.
