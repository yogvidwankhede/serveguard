# serveguard

A gateway for an OpenAI-compatible model server (built against vLLM), plus measurements of what
serving choices change.

- Bounded concurrency and a bounded queue: excess requests get 429 with `Retry-After`.
- Token and body size caps, streaming passthrough, `/healthz`, `/readyz`, Prometheus `/metrics`.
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
    python -m serveguard.gateway --upstream http://127.0.0.1:8000
    python experiments/bench.py --model qwen --out results/bench.json

## Limits
One machine and a very small model; Apple Silicon numbers do not predict data-center GPUs.
The benchmarks call vLLM directly, so gateway overhead is not measured. No authentication.
The gateway listens on loopback unless run from the container.

See [docs/runbook.md](docs/runbook.md).
