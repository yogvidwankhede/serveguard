# Research guide

How to reproduce what is here, where to change it, and questions worth pursuing next. None of
these are claimed to be unstudied: check the literature before claiming novelty for a result.

## Reproduce

```bash
make setup        # .venv with the gateway, ruff and matplotlib
make test
make smoke        # gateway overhead and fault tests, no model
make reproduce    # everything, into runs/latest; needs vLLM on PATH and the two models in experiments/config.toml
```

`experiments/run.py <name> --out runs/x` runs one experiment. It starts a fresh model server
where one is needed, so nothing is cached from an earlier run.

| Name | Question | Config section | Output |
|---|---|---|---|
| `overhead` | what does the gateway add? | `[overhead]` | `overhead.json` |
| `chaos` | what do clients see when the upstream fails? | `[chaos]` | `chaos.json` |
| `curves` | goodput and latency against offered load | `[curves]` | `curves.json`, `curves.svg` |
| `isolation` | can tenants detect each other's prompts by timing? | `[isolation]` | `isolation.json` |
| `fairness` | does one greedy client starve another? | `[fairness]` | `fairness.json` |
| `waste` | model work done after it stopped being wanted | `[waste]` | `waste.json` |
| `restart` | what happens when the model server is killed? | `[restart]` | `restart.json` |
| `overload` | a single burst above the admission limit | `[overload]` | `overload.json` |
| `prefix` | prefix caching off and on | `[prefix]` | `prefix.json` |
| `quantization` | do 4-bit weights change answers? | `[server]` | `quantization.json` |

Every JSON file records the date, chip, Python and vLLM versions, git commit and the config
section used. Per-request data is in `raw/<name>.jsonl.gz` (not for `waste`, `overload`, `prefix` or
`quantization`), so you can re-analyse without re-running. Seeds fix the arrival times and
prompts. They do not fix timing: expect latency to vary between runs and machines.

## Extension points

| Change | Where |
|---|---|
| admission policy | a class with `from_config(config)`, `slot(client, tokens)` and `pending`; load it with `--admission module:Class` (subclass `serveguard.admission.Admission`) |
| rate limiting | `RateLimiter.take` / `refund` in `ratelimit.py` |
| breaker policy | `CircuitBreaker.allow` / `record` in `resilience.py` |
| what may share cache | the `cache_salt` line in `Gateway._handle` |
| a new load setup | add `[[curves.setups]]` or `[[fairness.setups]]` to a config copy; no code |
| a new workload | `loadgen.prompt` and the `make_body` argument of `loadgen.run` |
| a different model server or GPU | `[server]`, or pass `--url` to a script directly |

A custom admission policy, tried against the fixed one:

```toml
[[curves.setups]]
name = "token budget"
flags = ["--admission", "mypolicy:TokenBudget", "--max-in-flight", "16"]
```

## Open questions

1. **Adaptive concurrency limit.** The limit here is fixed and was not tuned to the SLO. Can an
   additive-increase or latency-gradient controller (as in Netflix's `concurrency-limits`)
   match the best fixed limit across load and prompt lengths? In the committed `curves` run, 8 in
   flight with 4 queued held goodput under overload and 16 with 32 did not, but both limit and queue
   depth changed, so their effects are not separated. *Change:* new admission class.
   *Run:* `curves` with one setup per fixed limit and one for the controller.
2. **Token-aware admission.** Requests differ in cost by orders of magnitude. Does limiting
   in-flight prompt plus output tokens beat limiting requests on a mixed workload? *Change:*
   admission class using `tokens`; a `make_body` that mixes short and long requests.
3. **Queue discipline under overload.** The queue is first in, first out, so under overload it
   serves the requests closest to missing their deadline. Does last in, first out or
   deadline-aware dropping raise goodput? *Change:* admission class. *Run:* `curves` above
   capacity; compare `slo_attainment_of_ok`.
4. **Fair queueing instead of caps.** A per-client cap wastes capacity when only one client is
   active. Does weighted fair queueing protect the polite client without that waste? *Run:*
   `fairness`.
5. **Sharing without leaking.** Per-client salting also stops clients sharing a public system
   prompt. Trust groups are a one-line change; salting only after a shared boundary needs
   engine support ([one proposal](https://arxiv.org/abs/2608.09225), which this project has not
   evaluated). *Measure:* `isolation` AUC against cache hit rate.
6. **Breaker recovery lag.** After the model recovers, requests are refused for up to one
   cooldown. Can readiness probes or an adaptive cooldown shorten that without hammering a
   sick server? *Run:* `chaos` and `restart`.
7. **Does it transfer to GPUs?** All numbers are vllm-metal on one laptop chip with a
   0.6B-parameter model. Capacity, batching behaviour and the cache timing gap may all differ
   on CUDA with a larger model. *Run:* `reproduce` with a changed `[server]`.
8. **Is the timing leak still there through a real network?** `isolation` runs over loopback.
   Network jitter should lower the AUC per probe, though repeated probes recover signal.
   *Change:* add delay in front of the gateway, or run the client on another host.
