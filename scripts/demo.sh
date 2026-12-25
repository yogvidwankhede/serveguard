#!/bin/sh
# One request through the gateway against the stand-in model server. No model or GPU needed.
set -eu
PY=${PY:-.venv/bin/python}
"$PY" experiments/fake_upstream.py --port 18000 &
upstream=$!
"$PY" -m serveguard --upstream http://127.0.0.1:18000 --port 18080 &
gateway=$!
trap 'kill $gateway $upstream 2>/dev/null; wait' EXIT
i=0
until curl -sf http://127.0.0.1:18080/readyz >/dev/null; do
  i=$((i + 1))
  [ "$i" -lt 50 ] || { echo "gateway did not become ready" >&2; exit 1; }
  sleep 0.2
done
curl -sSf -i http://127.0.0.1:18080/v1/completions -H 'Content-Type: application/json' \
  -d '{"model": "qwen", "prompt": "hi", "max_tokens": 8}'
echo
curl -sSf http://127.0.0.1:18080/metrics | grep '^sg_requests_total'
