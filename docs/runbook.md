# Runbook

| Signal | Meaning | Action |
|---|---|---|
| `sg_requests_total{outcome="shed"}` rising | Demand exceeds admission limits | Check upstream latency; add replicas before raising `--max-in-flight` |
| `outcome="upstream_error"` | Model server unreachable or timed out | Check `/readyz` and the model server log |
| `outcome="broken_stream"` | Upstream failed mid-response | Clients must retry; check for server restarts or memory pressure |
| `/readyz` 503, `/healthz` 200 | Gateway fine, model not ready | Wait for model load, or restart the model server |
