"""What the gateway itself costs, against a stand-in upstream (no model).

Added latency: requests alternate between direct and via-gateway, one at a time, so both
see the same machine conditions. Throughput: a closed loop of small requests.
"""
import asyncio
import json
import random
import statistics
import time

import aiohttp
import common
from loadgen import percentile


async def timed(session, url, stream, headers):
    body = {"model": "m", "prompt": "x" * 2000, "max_tokens": 32, "stream": stream}
    start, first = time.perf_counter(), None
    async with session.post(url + "/v1/completions", json=body, headers=headers) as r:
        r.raise_for_status()
        async for _ in r.content.iter_any():
            first = first or time.perf_counter()
    return (first - start) * 1000, (time.perf_counter() - start) * 1000


def bootstrap_ci(values, rounds=2000, seed=0):
    r = random.Random(seed)
    medians = sorted(statistics.median(r.choices(values, k=len(values))) for _ in range(rounds))
    return [medians[int(0.025 * rounds)], medians[int(0.975 * rounds)]]


async def added_latency(direct, via, stream, headers, pairs, warmup):
    rows = []
    r = random.Random(1)
    async with aiohttp.ClientSession() as session:
        for i in range(pairs + warmup):
            order = [("direct", direct, {}), ("gateway", via, headers)]
            r.shuffle(order)
            row = {}
            for name, url, h in order:
                row[name] = await timed(session, url, stream, h)
            if i >= warmup:
                rows.append(row)
    out = {"pairs": pairs, "stream": stream}
    for index, metric in enumerate(("first_byte_ms", "total_ms")):
        diffs = [row["gateway"][index] - row["direct"][index] for row in rows]
        out[metric] = {
            "direct_p50": statistics.median(row["direct"][index] for row in rows),
            "gateway_p50": statistics.median(row["gateway"][index] for row in rows),
            "added_median": statistics.median(diffs), "added_median_ci95": bootstrap_ci(diffs),
            "added_p99_of_pairs": percentile(diffs, 99)}
    return out, rows


async def throughput(url, headers, concurrency, seconds):
    done = 0
    async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=0)) as session:
        end = time.monotonic() + seconds

        async def worker():
            nonlocal done
            while time.monotonic() < end:
                await timed(session, url, False, headers)
                done += 1

        await asyncio.gather(*[worker() for _ in range(concurrency)])
    return done / seconds


def main():
    args = common.arguments("overhead", __doc__, url=False)
    cfg, raw = args.cfg, []
    key = "bench-key"
    auth = {"Authorization": f"Bearer {key}"}
    env = {"SERVEGUARD_API_KEYS": f"bench:{key}"}
    results = {"latency": [], "throughput": []}
    big = ("--max-in-flight", "256", "--max-queued", "1024")
    with common.fake_upstream("--first-delay", "0.01", "--chunk-delay", "0.001") as (up, _):
        with common.gateway(up, *big, env=env) as url:
            for stream in (False, True):
                row, pairs = asyncio.run(added_latency(up, url, stream, auth, cfg["pairs"], cfg["warmup"]))
                raw += [{"stream": stream, **pair} for pair in pairs]
                results["latency"].append(row)
                print(json.dumps(row), flush=True)
    flags = ("--first-delay", "0", "--chunk-delay", "0", "--chunks", "1")
    with common.fake_upstream(*flags) as (up, _), common.gateway(up, *big, env=env) as url:
        for repeat in range(cfg["throughput_repeats"]):
            for name, target, headers in (("direct", up, {}), ("gateway", url, auth)):
                concurrency = cfg["throughput_concurrency"]
                rps = asyncio.run(throughput(target, headers, concurrency, cfg["throughput_seconds"]))
                results["throughput"].append(
                    {"target": name, "repeat": repeat, "concurrency": concurrency, "requests_per_s": rps})
                print(json.dumps(results["throughput"][-1]), flush=True)
    common.save_raw(args, "overhead", raw)
    common.save(args, "overhead", results)


if __name__ == "__main__":
    main()
