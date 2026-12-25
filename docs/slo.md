# Service level objectives

Written before the load tests were run, so the thresholds were not chosen to fit the results.
They apply to the reference workload: Qwen3-0.6B on one Apple M4 Max, about 600 words of prompt
with a unique prefix, 32 output tokens, streaming.

| Objective | Target |
|---|---|
| Latency, per admitted request | time to first token ≤ 1 s **and** end-to-end ≤ 3 s |
| Latency SLO attainment | ≥ 95% of admitted requests, at any offered load |
| Refusal speed | p99 of refusals ≤ 100 ms |
| Availability below capacity | ≥ 99.9% of requests get a 2xx |

Goodput is the rate of requests that succeed **and** meet the latency objective. Latency is
measured from the request's scheduled arrival time, so a stalled load generator cannot hide
queueing (coordinated omission).

Refusals (429) are deliberate and do not count against the latency objective; they do count
against goodput, which is why the two are reported together.

## Suggested alerts

| Condition | Why |
|---|---|
| `rate(sg_requests_total{outcome="shed"}[5m]) / rate(sg_requests_total[5m]) > 0.01` | capacity shortfall |
| `sg_breaker_state == 2` for 1 minute | model server failing |
| `histogram_quantile(0.95, rate(sg_first_byte_seconds_bucket[5m])) > 1` | latency objective at risk |
| `rate(sg_requests_total{outcome=~"upstream_error\|upstream_timeout\|broken_stream"}[5m]) > 0` | availability |
