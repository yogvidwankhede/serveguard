# serveguard

A small gateway that keeps an OpenAI-compatible model server (built against vLLM) usable under
overload and shared use, with a reproducible measurement of each thing it does.

![Goodput, time to first token and end-to-end latency against offered load](docs/curves.svg)

*Qwen3-0.6B on one Apple M4 Max. Open-loop Poisson load, medians of 3 runs of 20 s.
A request counts as goodput if its first token arrives within 1 s and it finishes within 3 s.*

## Headline results

- **Overload:** at 24 req/s offered, about twice what the server can handle, the gateway with 8 in
  flight and 4 queued still delivered 11.1 req/s of goodput (range 9.6–11.2) by refusing the rest.
  Calling the model directly delivered none.
- **A deep queue is nearly as bad as none:** with 16 in flight and 32 queued, goodput at the same
  load was 0.8 req/s (0.8–1.6).
- **Wasted work:** when a client gave up on a 1000-token reply after 1 s, the first version of the
  gateway let the model generate all 1000; this one stopped it at 150.
- **Cost:** 1.4–1.9 ms added per request at the median, 4.6–7.6 ms at p99.
- **Prefix-cache timing leak:** another client could tell a recently sent prompt from a new one
  with AUC 1.00 on a shared cache, and 0.48 (0.42–0.55, chance is 0.5) with per-client salting.
- **Negative:** no setup met all the [service level objectives](docs/slo.md), and in the fault
  test the circuit breaker lowered the share of successful requests (48% against 57%).

All numbers come from the files in [`results/`](results). The method, every table and the
caveats are in the [benchmark report](docs/benchmarks.md).

### Prefix-cache isolation

<!-- gen:isolation -->
| Cache | Trials | Hit p50 TTFT, ms | Miss p50 TTFT, ms | Attacker AUC (95% CI) |
| --- | --- | --- | --- | --- |
| shared cache | 100 | 18.9 | 74.8 | 1.00 (1.00–1.00) |
| salted per client | 100 | 75.1 | 75.1 | 0.48 (0.42–0.55) |
<!-- /gen -->

### One greedy client, one polite client

<!-- gen:fairness -->
| Setup | Polite client served, % | Polite p95 end-to-end s | Polite goodput req/s | Greedy goodput req/s |
| --- | --- | --- | --- | --- |
| no per-client limit | 29 (28–35) | 1.42 (1.41–1.43) | 0.2 (0.1–0.3) | 4.0 (3.9–4.1) |
| max 6 per client | 100 | 1.02 (1.00–1.12) | 1.9 (1.7–2.2) | 8.1 (8.0–8.6) |
| 6 req/s per client | 100 | 0.87 (0.86–0.95) | 1.9 (1.7–2.2) | 6.2 |
<!-- /gen -->

## What it does

- API keys, per-client request and token rate limits, per-client and global concurrency limits
  with a bounded queue (429 with `Retry-After`).
- Caps on everything that multiplies work: `max_tokens`, `max_completion_tokens`, `n`,
  `best_of`, list prompts.
- Deadlines, budgeted retries, circuit breaker, cancel on client disconnect, graceful drain.
- Per-client prefix-cache salt, W3C trace context, structured logs, Prometheus `/metrics`.
- Request text is never logged. The Docker image runs as a non-root user.

```mermaid
flowchart LR
    C[client] --> A[authenticate]
    A --> V[validate and cap]
    V --> R[rate limit]
    R --> B[circuit breaker]
    B --> Q[admission<br/>bounded queue]
    Q -->|retries on connect error, 502, 503| M[model server]
    M -->|stream| C
```

Design decisions and the threat model: [docs/architecture.md](docs/architecture.md).

## Quickstart

Python 3.11 or newer. No model is needed for the first three commands.

```bash
git clone https://github.com/yogvidwankhede/serveguard && cd serveguard
make setup        # virtualenv in .venv
make test         # lint and tests
make demo         # one request through the gateway to a stand-in upstream
```

In front of a real server (in two terminals, or put the first in the background):

```bash
vllm serve Qwen/Qwen3-0.6B --served-model-name qwen --port 8000
```

```bash
.venv/bin/python -m serveguard --upstream http://127.0.0.1:8000
```

```bash
curl http://127.0.0.1:8080/v1/completions -H 'Content-Type: application/json' \
  -d '{"model": "qwen", "prompt": "A queue is", "max_tokens": 16}'
```

With no API keys the gateway listens on loopback only. Configuration and operation are in the
[runbook](docs/runbook.md).

## Reproducing and extending

```bash
make smoke        # overhead and fault tests, no model needed
make reproduce    # every experiment into runs/latest; needs vLLM and both models
```

Settings and seeds are in [`experiments/config.toml`](experiments/config.toml). The
[research guide](docs/research.md) says how to change them, where the extension points are, and
which questions are still open.

## Limits

- One machine and a 0.6B model. Numbers from Apple Silicon do not predict data-center GPUs.
- Load runs are short (20–30 s, 3 repeats), and some points vary widely between repeats.
- Some experiments were run once: fault injection, server restart, burst and wasted work.
- State is per process: N replicas allow N times the configured limits.
- No TLS and no rate limit on unauthenticated requests. Put it behind something that does both.
- The Docker image and the [compose stack](compose.yaml) are tested in CI against a stand-in model,
  not with a real one, and were not run on the machine used for the results.
- Nothing here is a new technique. LiteLLM, the vLLM production stack router and Envoy AI
  Gateway do much more.

## Licence, data and citation

[Apache-2.0](LICENSE). To cite this work, see [CITATION.cff](CITATION.cff).

No third-party dataset is committed. Prompts are generated by the scripts in `experiments/`, and
`results/` holds timings plus the replies the model gave to generated arithmetic questions. The
models are not included: [`Qwen/Qwen3-0.6B`](https://huggingface.co/Qwen/Qwen3-0.6B) and its
[4-bit conversion](https://huggingface.co/mlx-community/Qwen3-0.6B-4bit) are published under
Apache-2.0; their own model cards are the authority on their terms.
