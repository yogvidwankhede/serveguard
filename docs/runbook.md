# Runbook

## Start

```bash
python -m serveguard keygen                     # put the sha256 in keys.json: {"team-a": "<sha256>"}
vllm serve Qwen/Qwen3-0.6B --served-model-name qwen --host 127.0.0.1 --port 8000
python -m serveguard --upstream http://127.0.0.1:8000 --keys-file keys.json
```

Every flag can also be set as `SERVEGUARD_<NAME>`. `python -m serveguard --help` lists them.

Probes: liveness `/healthz`, readiness `/readyz` (fails when the model is down or during drain).

## Run as a deployment

[`compose.yaml`](../compose.yaml) runs the gateway in a read-only, non-root container with a
health check, in front of a stand-in model server:

```bash
export SERVEGUARD_API_KEYS=me:$(openssl rand -hex 24)
docker compose up --build --wait
```

```bash
curl http://127.0.0.1:8080/v1/completions -H "Authorization: Bearer ${SERVEGUARD_API_KEYS#me:}" \
  -d '{"model": "qwen", "prompt": "hi", "max_tokens": 8}'
```

```bash
docker compose down
```

For a real model server, set `UPSTREAM` to its address and add `--no-deps gateway` to the `up`
command. A server on the same Linux host also needs an `extra_hosts` entry to be reachable as
`host.docker.internal`; that setup has not been tested.

## Check a deployment

`make stack` (or `python scripts/stack_test.py`) brings the compose stack up and checks, in order:
probes, key enforcement, a light open-loop load with no failures, a model outage (not ready, fast
5xx, breaker opens), recovery without a gateway restart, and a SIGTERM during running requests
(all complete, exit code 0). `--local` runs the same checks on two processes without Docker. CI
runs the compose version on every push. It tests behaviour, not performance.

## Deploy and drain

On SIGTERM the gateway fails `/readyz`, keeps serving for `--drain-delay` (5 s) so load
balancers can notice, then answers new requests with 503, waits up to `--drain-timeout`
(30 s) for running ones and exits. Give the orchestrator a grace period longer than the sum
(Docker: `--stop-timeout 45`; Kubernetes: `terminationGracePeriodSeconds: 45`).

## Signals

| Signal | Meaning | Action |
|---|---|---|
| `sg_requests_total{outcome="shed"}` rising | demand exceeds admission limits | check upstream latency; add model replicas before raising `--max-in-flight` |
| `outcome="rate_limited"` for one client (`sg_client_requests_total`) | that client exceeds its budget | talk to the client, or raise the limit |
| `sg_breaker_state` 2 | at least half of recent upstream calls failed | check the model server log; it closes by itself once a probe succeeds |
| `outcome="upstream_error"` | cannot reach the model server, or it answered badly | `/readyz`, model server process and memory |
| `outcome="upstream_timeout"` | model server accepted but did not answer in time | look for a stuck engine or an overlong queue inside vLLM; restart it |
| `outcome="broken_stream"` | upstream failed mid-response | clients must retry; check for restarts or memory pressure |
| `sg_retries_total` rising | connection refusals or 502/503 | usually precedes the breaker opening |
| `outcome="unauthorized"` rising | wrong or revoked key, or probing | find the source at the load balancer |
| `/readyz` 503, `/healthz` 200 | gateway fine, model not ready | wait for model load, or restart the model server |

## Incidents

**Model server crashed.** Restart it. The gateway needs no restart: requests fail fast while
the breaker is open and resume after one successful probe. Expect a few seconds of extra
refusals beyond the model's own load time.

**Latency high but nothing refused.** Admission limits are above what the model can serve
within the SLO. Lower `--max-in-flight` and `--max-queued`: in the [load test](benchmarks.md) a
32-deep queue missed the latency target under overload even though nothing failed.

**One client starving others.** Set `--max-per-client`, `--requests-per-s` or
`--tokens-per-min`.

**Key leaked.** Remove its digest from the keys file and restart (keys are read at start).

**Cache hit rate fell after upgrading.** Per-client salting is on by default. If all clients
are one trust domain, pass `--share-prefix-cache`.
