"""Measure throughput and latency of an OpenAI-compatible server, with shared or unique prefixes.

Shared prefixes let a prefix cache reuse work; unique prefixes (same length) defeat it.
"""
import argparse
import asyncio
import json
import random
import statistics
import time

import aiohttp

WORDS = "the of and to in a is that for on model server request token cache latency batch".split()


def prompt(shared, i, prefix_words=600):
    r = random.Random(0 if shared else 1000 + i)
    prefix = " ".join(r.choice(WORDS) for _ in range(prefix_words))
    return f"{prefix}\n\nRequest {i}: write one sentence about queues."


async def one(session, url, model, text, max_tokens):
    start, first, tokens = time.monotonic(), None, 0
    body = {"model": model, "prompt": text, "max_tokens": max_tokens, "temperature": 0, "stream": True}
    async with session.post(url + "/v1/completions", json=body) as r:
        r.raise_for_status()
        async for line in r.content:
            if line.startswith(b"data: ") and line.strip() != b"data: [DONE]":
                if json.loads(line[6:])["choices"][0].get("text"):
                    first = first or time.monotonic()
                    tokens += 1
    end = time.monotonic()
    return (first or end) - start, end - start, tokens


async def bench(url, model, shared, concurrency, requests, max_tokens, offset):
    limit = asyncio.Semaphore(concurrency)
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=600)) as session:
        async def run(i):
            async with limit:
                return await one(session, url, model, prompt(shared, i + offset), max_tokens)
        start = time.monotonic()
        rows = await asyncio.gather(*[run(i) for i in range(requests)])
        wall = time.monotonic() - start
    ttft = sorted(r[0] for r in rows)
    return {"shared_prefix": shared, "concurrency": concurrency, "requests": requests,
            "requests_per_s": requests / wall, "chunks_per_s": sum(r[2] for r in rows) / wall,
            "ttft_p50_s": statistics.median(ttft), "ttft_p95_s": ttft[int(0.95 * (len(ttft) - 1))],
            "latency_p50_s": statistics.median(r[1] for r in rows)}


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--model", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--requests", type=int, default=32)
    p.add_argument("--max-tokens", type=int, default=32)
    p.add_argument("--repeats", type=int, default=3)
    a = p.parse_args()
    results = []
    offset = 0
    # warm-up, discarded
    asyncio.run(bench(a.url, a.model, False, 4, 4, 8, 900000))
    for rep in range(a.repeats):
        for concurrency in (1, 4, 16):
            for shared in (False, True):
                row = asyncio.run(bench(a.url, a.model, shared, concurrency,
                                        a.requests, a.max_tokens, offset))
                offset += a.requests  # never resend a unique prompt
                row["repeat"] = rep
                results.append(row)
                print(json.dumps(row), flush=True)
    with open(a.out, "w") as f:
        json.dump(results, f, indent=1)


if __name__ == "__main__":
    main()
