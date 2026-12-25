"""Open-loop load generator: Poisson arrivals that do not wait for earlier requests to finish.

A closed-loop benchmark slows its own arrival rate when the server slows down, which hides
overload. Here every request has a scheduled time and latency is measured from that time.

    python experiments/loadgen.py --url http://127.0.0.1:8080 --model qwen --rate 8 --duration 30
"""
import argparse
import asyncio
import json
import random
import time

import aiohttp

WORDS = "the of and to in a is that for on model server request token cache latency batch".split()
SLO_TTFT_S, SLO_E2E_S = 1.0, 3.0  # docs/slo.md


def prompt(seed, words=600):
    r = random.Random(seed)
    return " ".join(r.choice(WORDS) for _ in range(words)) + "\n\nWrite one sentence about queues."


def arrivals(rate, duration, seed):
    r, t, out = random.Random(seed), 0.0, []
    while (t := t + r.expovariate(rate)) < duration:
        out.append(t)
    return out


async def send(session, url, body, headers, scheduled):
    """One streaming request. Times are seconds since `scheduled` (a monotonic timestamp)."""
    row = {"status": None, "ttft": None, "e2e": None, "tokens": 0, "ok": False, "error": None}
    try:
        async with session.post(url + "/v1/completions", json=body, headers=headers) as r:
            row["status"] = r.status
            if r.status == 200:
                done = False
                async for line in r.content:
                    if line.strip() == b"data: [DONE]":
                        done = True
                    elif line.startswith(b"data: "):
                        choices = json.loads(line[6:]).get("choices")
                        if choices and choices[0].get("text"):
                            row["ttft"] = row["ttft"] or time.monotonic() - scheduled
                            row["tokens"] += 1
                row["ok"] = done  # a stream without [DONE] was cut short
            else:
                payload = await r.json(content_type=None)
                error = payload.get("error") if isinstance(payload, dict) else None
                kind = error.get("type") if isinstance(error, dict) else None
                row["error"] = kind or f"status {r.status}"
    except (aiohttp.ClientError, TimeoutError, ValueError) as e:
        row["error"] = type(e).__name__
    row["e2e"] = time.monotonic() - scheduled
    return row


async def run(url, model, rate, duration, seed=0, max_tokens=32, headers=None,
              make_body=None, request_timeout=120.0):
    """Send the schedule, wait for every response, return one row per request."""
    make_body = make_body or (lambda i: {"prompt": prompt(seed * 1_000_000 + i)})
    schedule = arrivals(rate, duration, seed)
    bodies = [{"model": model, "max_tokens": max_tokens, "temperature": 0, "stream": True,
               **make_body(i)} for i in range(len(schedule))]
    connector = aiohttp.TCPConnector(limit=0)  # never queue inside the generator
    async with aiohttp.ClientSession(connector=connector,
                                     timeout=aiohttp.ClientTimeout(total=request_timeout)) as session:
        start = time.monotonic()

        async def one(at, body):
            await asyncio.sleep(max(0.0, start + at - time.monotonic()))
            lag = time.monotonic() - start - at
            row = await send(session, url, body, headers or {}, start + at)
            return {"at": round(at, 4), "lag": lag, **row}

        return await asyncio.gather(*[one(at, b) for at, b in zip(schedule, bodies, strict=True)])


def percentile(values, q):
    """Nearest-rank percentile; None for no data."""
    if not values:
        return None
    values = sorted(values)
    return values[max(0, -(-len(values) * q // 100) - 1)]


def summarize(rows, duration):
    ok = [r for r in rows if r["ok"]]
    good = [r for r in ok if (r["ttft"] or r["e2e"]) <= SLO_TTFT_S and r["e2e"] <= SLO_E2E_S]
    refused = [r for r in rows if r["status"] == 429]
    out = {"arrivals": len(rows), "offered_per_s": len(rows) / duration, "ok": len(ok),
           "refused_429": len(refused), "failed": len(rows) - len(ok) - len(refused),
           "goodput_per_s": len(good) / duration,
           "slo_attainment_of_ok": len(good) / len(ok) if ok else None,
           "refusal_p99_s": percentile([r["e2e"] for r in refused], 99),
           "max_generator_lag_s": max((r["lag"] for r in rows), default=0)}
    for name in ("ttft", "e2e"):
        values = [r[name] for r in ok if r[name] is not None]
        for q in (50, 95, 99):
            out[f"{name}_p{q}_s"] = percentile(values, q)
    return out


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--url", default="http://127.0.0.1:8080")
    p.add_argument("--model", default="qwen")
    p.add_argument("--rate", type=float, required=True, help="requests per second")
    p.add_argument("--duration", type=float, default=30)
    p.add_argument("--max-tokens", type=int, default=32)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--api-key")
    a = p.parse_args()
    headers = {"Authorization": f"Bearer {a.api_key}"} if a.api_key else None
    rows = asyncio.run(run(a.url, a.model, a.rate, a.duration, a.seed, a.max_tokens, headers))
    print(json.dumps(summarize(rows, a.duration), indent=1))


if __name__ == "__main__":
    main()
