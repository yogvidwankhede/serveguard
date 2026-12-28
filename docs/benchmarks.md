# Benchmark report

Every table here is generated from [`results/`](../results) by `experiments/report.py`, and a
test fails if a table and its data disagree. Settings are in
[`experiments/config.toml`](../experiments/config.toml).

## Setup

Model server: vLLM with the vllm-metal plugin, `Qwen/Qwen3-0.6B`, one Apple M4 Max (36 GB).
The gateway, the model server and the load generator shared that machine, and other work was
running on it too.

<!-- gen:meta -->
| Experiment | Date | Chip | Python | vLLM | Commit |
| --- | --- | --- | --- | --- | --- |
| `overhead` | 2026-12-25 | Apple M4 Max | 3.12.16 | 0.35.0+cpu | `00cc2f2` |
| `chaos` | 2026-12-25 | Apple M4 Max | 3.12.16 | 0.35.0+cpu | `07e08fa` |
| `breaker` | 2026-12-27 | Apple M4 Max | 3.12.16 | 0.35.0+cpu | `391aaf7` |
| `curves` | 2026-12-25 | Apple M4 Max | 3.12.16 | 0.35.0+cpu | `00cc2f2` |
| `isolation` | 2026-12-25 | Apple M4 Max | 3.12.16 | 0.35.0+cpu | `00cc2f2` |
| `fairness` | 2026-12-25 | Apple M4 Max | 3.12.16 | 0.35.0+cpu | `00cc2f2` |
| `waste` | 2026-12-25 | Apple M4 Max | 3.12.16 | 0.35.0+cpu | `1c54a0f` |
| `restart` | 2026-12-25 | Apple M4 Max | 3.12.16 | 0.35.0+cpu | `00cc2f2` |
| `overload` | 2026-12-25 | Apple M4 Max | 3.12.16 | 0.35.0+cpu | `00cc2f2` |
| `prefix` | 2026-12-25 | Apple M4 Max | 3.12.16 | 0.35.0+cpu | `00cc2f2` |
| `quantization` | 2026-12-25 | Apple M4 Max | 3.12.16 | 0.35.0+cpu | `00cc2f2` |
<!-- /gen -->

## Gateway overhead

Measured against a stand-in upstream, so the model's own variation does not hide the cost.
Requests alternate between direct and through the gateway, with authentication on.

<!-- gen:overhead -->
| Request | Timed to | Direct p50, ms | Added median, ms (95% CI) | Added p99, ms |
| --- | --- | --- | --- | --- |
| non-streaming | first byte | 47.28 | 1.83 (1.71–1.95) | 5.35 |
| non-streaming | whole response | 47.31 | 1.92 (1.77–2.02) | 5.35 |
| streaming | first byte | 13.44 | 1.78 (1.68–1.86) | 4.56 |
| streaming | whole response | 59.07 | 1.38 (1.22–1.61) | 7.60 |

600 alternating pairs per row.

| Closed loop, 64 concurrent | Requests/s, median (range) |
| --- | --- |
| direct | 20610 (20551–20693) |
| gateway | 6984 (6959–7056) |
<!-- /gen -->

The throughput ceiling of one gateway process is about a third of the stand-in's, and far above
the roughly 11 req/s this model server reached.

## Latency and goodput against load

Open-loop Poisson arrivals: requests are sent on schedule whether or not earlier ones have
finished, and latency is measured from the scheduled time. Unique prompts of about 600 words,
32 output tokens. Cells are the median over 3 repeats, with the range.

![Load curves](curves.svg)

<!-- gen:curves -->
| Setup | Offered req/s | Goodput req/s | Within SLO, % of admitted | p95 TTFT s | p95 end-to-end s | Refused | Failed |
| --- | --- | --- | --- | --- | --- | --- | --- |
| direct | 2 | 1.9 (1.8–2.1) | 100 | 0.39 (0.30–0.43) | 0.56 (0.47–0.66) | 0 | 0 |
| gateway 16+32 | 2 | 1.9 (1.8–2.1) | 100 | 0.41 | 0.62 (0.56–0.63) | 0 | 0 |
| gateway 8+4 | 2 | 1.9 (1.8–2.1) | 100 | 0.39 (0.17–0.41) | 0.55 (0.41–0.63) | 0 | 0 |
| direct | 4 | 3.7 (3.3–4.5) | 100 (96–100) | 0.38 (0.34–0.89) | 0.63 (0.54–1.16) | 0 | 0 |
| gateway 16+32 | 4 | 3.6 (3.5–4.5) | 100 (99–100) | 0.34 (0.17–0.77) | 0.62 (0.46–1.03) | 0 | 0 |
| gateway 8+4 | 4 | 3.7 (3.5–4.2) | 100 (96–100) | 0.41 (0.18–0.89) | 0.57 (0.46–1.17) | 0 | 0 |
| direct | 6 | 6.2 (5.3–6.4) | 100 (85–100) | 0.34 (0.27–1.97) | 0.85 (0.77–3.98) | 0 | 0 |
| gateway 16+32 | 6 | 6.2 (6.2–6.4) | 100 | 0.34 (0.27–0.40) | 0.84 (0.78–1.33) | 0 | 0 |
| gateway 8+4 | 6 | 6.2 (5.7–6.2) | 100 (92–100) | 0.42 (0.34–1.19) | 0.93 (0.72–1.46) | 1 (0–4) | 0 |
| direct | 8 | 7.0 (6.8–7.5) | 92 (86–100) | 1.14 (0.44–2.08) | 3.24 (1.34–4.32) | 0 | 0 |
| gateway 16+32 | 8 | 6.8 (5.5–8.8) | 100 (73–100) | 0.63 (0.42–2.38) | 1.63 (1.30–3.23) | 0 | 0 |
| gateway 8+4 | 8 | 7.2 (6.7–7.5) | 100 (94–100) | 0.68 (0.43–1.93) | 1.01 (0.74–2.31) | 3 (2–22) | 0 |
| direct | 10 | 8.9 (6.0–10.1) | 90 (56–99) | 0.69 (0.63–2.04) | 3.39 (2.77–5.97) | 0 | 0 |
| gateway 16+32 | 10 | 9.3 (9.2–10.0) | 93 (87–98) | 1.09 (0.80–1.15) | 2.09 (1.61–2.13) | 0 | 0 |
| gateway 8+4 | 10 | 9.6 (9.2–9.8) | 100 | 0.63 (0.56–0.64) | 1.07 (1.07–1.10) | 13 (12–18) | 0 |
| direct | 12 | 0.8 (0.7–9.2) | 6 (6–85) | 1.19 (0.57–2.47) | 8.70 (3.50–9.62) | 0 | 0 |
| gateway 16+32 | 12 | 10.1 (0.8–10.8) | 80 (7–100) | 1.58 (0.83–3.11) | 2.44 (1.96–4.03) | 0 (0–14) | 0 |
| gateway 8+4 | 12 | 10.8 (9.8–10.8) | 100 | 0.71 (0.64–0.73) | 1.14 (1.13–1.18) | 34 (19–59) | 0 |
| direct | 16 | 0.0 (0.0–0.1) | 0 (0–1) | 5.51 (2.74–7.64) | 11.74 (9.28–13.63) | 0 | 0 |
| gateway 16+32 | 16 | 1.6 (0.0–1.8) | 12 (0–14) | 3.15 (3.00–3.30) | 4.12 (4.11–4.25) | 79 (38–95) | 0 |
| gateway 8+4 | 16 | 10.8 (9.3–10.9) | 99 (95–100) | 0.86 (0.60–1.22) | 1.23 (1.17–1.68) | 117 (82–142) | 0 |
| direct | 24 | 0.0 | 0 | 15.74 (15.72–15.87) | 20.23 (19.80–20.46) | 0 | 0 |
| gateway 16+32 | 24 | 0.8 (0.8–1.6) | 6 (6–12) | 3.27 (3.25–3.29) | 4.12 (4.10–4.14) | 212 (192–214) | 0 |
| gateway 8+4 | 24 | 11.1 (9.6–11.2) | 100 (95–100) | 0.85 (0.85–1.00) | 1.26 (1.19–1.35) | 252 (231–277) | 0 |
<!-- /gen -->

What the table shows:

- Up to 6 req/s the three setups are hard to tell apart.
- Called directly, the server falls off a cliff: at 16 req/s and above almost nothing meets the
  objective, although every request eventually succeeds.
- 8 in flight and 4 queued holds goodput near 11 req/s out to 24 req/s offered.
- 16 in flight and 32 queued collapses too (1.6 req/s at 16, 0.8 at 24). Admitted requests wait
  behind a long queue and miss the first-token target.
- At 12 req/s the direct and 16+32 runs are bimodal: some repeats are fine and some collapse.
  Three repeats are not enough to place that knee precisely.

The limits were picked by hand, not tuned.

## Against the service level objectives

The objectives in [slo.md](slo.md) were written before these runs.

| Objective | Result |
|---|---|
| ≥ 95% of admitted requests within latency target, at any load | Met in the median by 8+4 only. Its worst single repeat was 92% (at 6 req/s). Direct fails from 8 req/s, 16+32 from 10. |
| p99 refusal time ≤ 100 ms | **Not met.** Most refusals took a few milliseconds, but a request that waits out the 8+4 setup's 1 s queue timeout is refused after about 1 s. |
| ≥ 99.9% of requests succeed below capacity | **Not met** by 8+4: Poisson bursts fill 12 slots well below the average capacity, so it refuses a few requests from 6 req/s up. |

So the settings that protect latency buy it with refusals, including some that the server could
have absorbed. No setup tested meets all three.

## Fairness between clients

One client offers 30 req/s and another 2 req/s through a gateway with 8 in flight and 8 queued.

<!-- gen:fairness -->
| Setup | Polite client served, % | Polite p95 end-to-end s | Polite goodput req/s | Greedy goodput req/s |
| --- | --- | --- | --- | --- |
| no per-client limit | 29 (28–35) | 1.42 (1.41–1.43) | 0.2 (0.1–0.3) | 4.0 (3.9–4.1) |
| max 6 per client | 100 | 1.02 (1.00–1.12) | 1.9 (1.7–2.2) | 8.1 (8.0–8.6) |
| 6 req/s per client | 100 | 0.87 (0.86–0.95) | 1.9 (1.7–2.2) | 6.2 |
<!-- /gen -->

Without a per-client limit the polite client was mostly refused. Either limit served all of its
requests. The greedy client also did better under a limit than without one.

## Prefix-cache isolation

A victim sends a secret prompt. An attacker with its own key sends the same prompt, or one
nobody sent, and times the first token. AUC 1.0 means the attacker can always tell which.

<!-- gen:isolation -->
| Cache | Trials | Hit p50 TTFT, ms | Miss p50 TTFT, ms | Attacker AUC (95% CI) |
| --- | --- | --- | --- | --- |
| shared cache | 100 | 18.9 | 74.8 | 1.00 (1.00–1.00) |
| salted per client | 100 | 75.1 | 75.1 | 0.48 (0.42–0.55) |
<!-- /gen -->

Salting removes the signal in this test. It also removes prompt sharing between clients, and the
table under [prefix caching](#prefix-caching) shows what sharing is worth. This tests one timing
channel on one server, not every side channel.

## Faults

A scripted upstream (no model) fails in turn with 503s, hangs, cut streams and a process kill,
under 40 req/s. Resilience off means no retries and no breaker. One run of each.

<!-- gen:chaos -->
| Phase | Resilience on: client outcomes | Upstream got | Resilience off: client outcomes | Upstream got |
| --- | --- | --- | --- | --- |
| healthy | 211 ok | 211 | 211 ok | 211 |
| 503s | 185 circuit_open, 14 upstream 503 | 25 | 199 upstream 503 | 198 |
| healthy | 165 ok, 24 circuit_open | 165 | 189 ok | 189 |
| hang | 139 circuit_open, 59 upstream_timeout | 59 | 198 upstream_timeout | 198 |
| healthy | 117 ok, 53 circuit_open, 1 truncated | 117 | 171 ok | 170 |
| cut streams | 196 circuit_open, 14 truncated | 15 | 210 truncated | 210 |
| healthy | 144 ok, 52 circuit_open, 7 truncated, 1 upstream_error | 152 | 197 ok, 6 truncated, 1 upstream_error | 204 |
| killed | 177 circuit_open, 10 upstream_error | n/a | 187 upstream_error | n/a |
| healthy | 288 ok, 55 circuit_open, 1 upstream_error | 288 | 330 ok, 14 upstream_error | 330 |

| Setup | Succeeded | Retries |
| --- | --- | --- |
| resilience on | 925 of 1913 (48.4%) | 21 |
| resilience off | 1098 of 1913 (57.4%) | 0 |
<!-- /gen -->

The breaker stopped most traffic reaching a failing upstream, and during a hang it failed
requests in milliseconds instead of after the 1 s timeout. It also **lowered the share of
successful requests**. This run used a 1 s cooldown. An earlier version of this report said
the cooldown was 5 s, the same as the phase length; that was wrong.

### Why, and what the cooldown changes

Every fault in this schedule is total: nothing can succeed while it lasts. A breaker therefore
cannot add successes here. It can only spare the upstream and fail fast, and it pays with the
requests it still refuses after the upstream is healthy again. Three repeats per setup, median
(range):

<!-- gen:breaker -->
| Setup | Succeeded, % | Sent to a failing upstream | Refused after recovery | p50 time to fail during a hang, ms |
| --- | --- | --- | --- | --- |
| no breaker, no retries | 57.3 (56.7–57.4) | 604 (596–607) | 0 | 1002 |
| cooldown 0.25 s | 53.8 (53.1–54.6) | 119 (114–121) | 67 (65–99) | 2 (1–2) |
| cooldown 1 s | 47.8 (46.9–50.6) | 97 (94–100) | 201 (143–202) | 2 (1–2) |
| cooldown 5 s | 40.8 (40.7–40.9) | 86 (83–90) | 333 (317–337) | 2 |
<!-- /gen -->

A shorter cooldown gets back most of the loss and sends a little more to the failing upstream.
No cooldown tested matched having no breaker. The gateway's default is 5 s, the costliest value
here; for outages as short as these, `--breaker-cooldown 1` or less is the better choice. The
default was not changed, because these five-second phases are not a basis for it. Partial
failures, or an upstream that degrades further under load, are where a breaker could raise
success; neither was tested. The sweep ran with `experiments/breaker.py` before it was
committed, so the commit recorded for it is the one below that change.

## Server restart

vLLM is killed with SIGKILL under load and started again. One run.

<!-- gen:restart -->
| Phase | Requests | Outcomes | p50 time to failure, ms |
| --- | --- | --- | --- |
| before kill | 71 | 69 ok, 2 upstream_error | 58 |
| server down | 79 | 69 circuit_open, 9 upstream_error, 1 ok | 3 |
| after restart | 226 | 223 ok, 3 circuit_open | 1 |

4 req/s. Killed at 15.0 s, healthy again at 31.7 s, first success 1.2 s after that.
<!-- /gen -->

Phases are split at the time the killed process was reaped, just after the signal. The two
errors before the kill were sent in the last tenth of a second and are most likely requests the
kill itself cut off.

## Burst

64 simultaneous requests, 8 in flight and 8 queued. One run.

<!-- gen:overload -->
| Burst | 200 | 429 | Slowest refusal, ms |
| --- | --- | --- | --- |
| 64 | 16 | 48 | 6 |
<!-- /gen -->

## Wasted model work

This gateway against the first version of it, with token counts from vLLM's own metrics. One run.
The cap is on each output: a request may still ask for several outputs, up to `--max-choices`, so
`n=4` is allowed to produce 4 × 1024 tokens. The first version capped `max_tokens` only, and
`max_completion_tokens` got around it.

<!-- gen:waste -->
| Gateway | Case | Status | Tokens generated | Server busy, s |
| --- | --- | --- | --- | --- |
| first version | client gives up after 1 s of a 1000-token reply | client gave up | 1000 | 7.6 |
| first version | asks for n=4 x 3000 tokens, cap is 1024 | 200 | 12000 | 24.9 |
| this version | client gives up after 1 s of a 1000-token reply | client gave up | 150 | 3.0 |
| this version | asks for n=4 x 3000 tokens, cap is 1024 | 200 | 4096 | 8.4 |
<!-- /gen -->

## Prefix caching

This one calls vLLM directly, to show what the cache is worth. Shared means all prompts start
with the same text.

<!-- gen:prefix -->
| Prefix | Concurrency | Req/s, cache off | Req/s, cache on | p50 TTFT ms, off | p50 TTFT ms, on |
| --- | --- | --- | --- | --- | --- |
| shared | 1 | 4.3 | 5.5 | 76 | 23 |
| shared | 4 | 9.2 | 19.3 (19.3–19.4) | 261 (260–261) | 41 (41–42) |
| shared | 16 | 11.6 | 35.0 (34.8–35.1) | 584 (583–585) | 88 (87–89) |
| unique | 1 | 4.3 | 4.3 (4.2–4.3) | 76 | 76 (76–77) |
| unique | 4 | 9.2 | 9.1 (9.1–9.2) | 261 (260–262) | 263 (262–264) |
| unique | 16 | 11.6 | 11.5 | 583 (568–583) | 585 (574–589) |
<!-- /gen -->

With a shared prefix, caching roughly tripled throughput at concurrency 16. With unique
prefixes it made no difference.

## Quantization

200 two-digit additions at temperature 0, BF16 against the `mlx-community` 4-bit conversion. A
reply counts if the first number on its first line is right.

<!-- gen:quantization -->
| Weights | Correct | Accuracy (95% Wilson) |
| --- | --- | --- |
| BF16 | 200 of 200 | 100% (98–100) |
| 4-bit | 178 of 200 | 89% (84–93) |

22 answers lost, 0 gained. Identical completions: 0%.
<!-- /gen -->

This is one narrow task and one conversion. It shows that 4-bit weights can change answers, not
how much they would on other tasks.

## What these results do not show

- Behavior on data-center GPUs, larger models, long generations or mixed request lengths.
- Long-running stability. Each load point lasted 20 s.
- Whether other limit settings would meet all the objectives. See the open questions in
  [research.md](research.md).
