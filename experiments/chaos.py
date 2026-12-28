"""Steady load while the upstream fails in turn: killed, 503s, hangs, cut streams.

Runs the gateway with resilience on and with it off (no retries, breaker never opens), and
counts outcomes per phase. Uses the stand-in upstream, so it needs no model.
"""
import asyncio
import collections
import json
import time
import urllib.request

import common
import loadgen

PHASES = [("healthy", "ok", 5), ("503s", "503", 5), ("healthy", "ok", 5), ("hang", "hang", 5),
          ("healthy", "ok", 5), ("cut streams", "cut", 5), ("healthy", "ok", 5),
          ("killed", "kill", 5), ("healthy", "ok", 8)]
SETUPS = {"resilience on": ("--breaker-cooldown", "1"),
          "resilience off": ("--max-retries", "0", "--breaker-min-volume", "1000000")}


def post(url, data):
    request = urllib.request.Request(url, json.dumps(data).encode(), {"Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(request, timeout=5))


def stats(url):
    return json.load(urllib.request.urlopen(url + "/stats", timeout=5))


async def drive(url, upstream, port, process, restarted, rate, seed):
    """Apply the fault schedule; return how many requests the upstream saw in each phase."""
    total = sum(p[2] for p in PHASES)
    load = asyncio.create_task(loadgen.run(url, "m", rate, total, seed=seed, request_timeout=30,
                                           make_body=lambda i: {"prompt": "x"}))
    received, start, at = [], time.monotonic(), 0
    for _, mode, seconds in PHASES:
        before = 0 if process is None else (await asyncio.to_thread(stats, upstream))["received"]
        if mode == "kill":
            process.kill()
            process.wait()
            process = None
        else:
            if process is None:
                context = common.fake_upstream(port=port)
                _, process = await asyncio.to_thread(context.__enter__)
                restarted.append(context)
                before = 0
            await asyncio.to_thread(post, upstream + "/fault", {"mode": mode})
        at += seconds
        await asyncio.sleep(max(0, start + at - time.monotonic()))
        after = None if process is None else (await asyncio.to_thread(stats, upstream))["received"]
        received.append(None if after is None else after - before)
    return await load, received


def run_setup(flags, rate, seed):
    """One pass through the schedule with its own upstream and gateway."""
    port = common.free_port()
    restarted = []
    with common.fake_upstream(port=port) as (upstream, process):
        common_flags = ("--first-byte-timeout", "1", "--max-in-flight", "64", "--max-queued", "64")
        with common.gateway(upstream, *common_flags, *flags) as url:
            rows, received = asyncio.run(drive(url, upstream, port, process, restarted, rate, seed))
            retries = common.scrape(url, "sg_retries_total")
    for context in restarted:
        context.__exit__(None, None, None)
    return rows, received, retries


def main():
    args = common.arguments("chaos", __doc__, url=False)
    results, raw = [], []
    for setup, flags in SETUPS.items():
        rows, received, retries = run_setup(flags, args.cfg["rate"], args.cfg["seed"])
        phases, at = [], 0
        raw += [{"setup": setup, **row} for row in rows]
        for (name, _, seconds), seen in zip(PHASES, received, strict=True):
            inside = [r for r in rows if at <= r["at"] < at + seconds]
            outcomes = collections.Counter(
                "ok" if r["ok"] else r["error"] if r["status"] != 200 else "truncated" for r in inside)
            phases.append({"phase": name, "seconds": seconds, "requests": len(inside),
                           "outcomes": dict(outcomes), "upstream_received": seen,
                           "failed_p50_s": loadgen.percentile([r["e2e"] for r in inside if not r["ok"]], 50)})
            at += seconds
        results.append({"setup": setup, "retries": retries, "phases": phases})
        for row in phases:
            print(setup, json.dumps(row), flush=True)
    common.save_raw(args, "chaos", raw)
    common.save(args, "chaos", {"runs": results})


if __name__ == "__main__":
    main()
