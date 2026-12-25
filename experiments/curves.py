"""Latency and goodput against offered load: vLLM called directly and through the gateway.

Needs a running vLLM server (--url). Every run sends prompts the server has not seen.
"""
import argparse
import asyncio
import json
import statistics
import time

import common
import loadgen

SETUPS = {
    "direct": None,
    "gateway 16+32": ("--max-in-flight", "16", "--max-queued", "32"),
    "gateway 8+4": ("--max-in-flight", "8", "--max-queued", "4", "--queue-timeout", "1"),
}


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--rates", type=float, nargs="+", default=[2, 4, 6, 8, 10, 12, 16, 24])
    p.add_argument("--duration", type=float, default=30)
    p.add_argument("--repeats", type=int, default=3)
    p.add_argument("--out", default="results/curves.json")
    a = p.parse_args()
    asyncio.run(loadgen.run(a.url, "qwen", 4, 10, seed=999))  # warm-up, discarded
    runs, seed = [], int(time.time()) % 100000
    for repeat in range(a.repeats):
        for rate in a.rates:
            seed += 1
            for setup, flags in SETUPS.items():
                # Same arrival times for every setup; a different prompt prefix for each.
                def body(i, seed=seed, setup=setup):
                    return {"prompt": loadgen.prompt(f"{seed}-{setup}-{i}")}

                if flags is None:
                    rows = asyncio.run(loadgen.run(a.url, "qwen", rate, a.duration, seed, make_body=body))
                else:
                    with common.gateway(a.url, *flags) as url:
                        rows = asyncio.run(loadgen.run(url, "qwen", rate, a.duration, seed, make_body=body))
                row = {"setup": setup, "rate": rate, "repeat": repeat,
                       **loadgen.summarize(rows, a.duration)}
                runs.append(row)
                print(json.dumps(row), flush=True)
                common.save(a.out, {"duration_s": a.duration, "runs": runs})
                time.sleep(3)
    medians = []
    for setup in SETUPS:
        for rate in a.rates:
            group = [r for r in runs if r["setup"] == setup and r["rate"] == rate]
            row = {"setup": setup, "rate": rate}
            for key in ("goodput_per_s", "ttft_p95_s", "e2e_p95_s", "slo_attainment_of_ok",
                        "ok", "arrivals", "refused_429", "failed", "refusal_p99_s"):
                values = [r[key] for r in group if r[key] is not None]
                row[key] = statistics.median(values) if values else None
            medians.append(row)
    common.save(a.out, {"duration_s": a.duration, "medians": medians, "runs": runs})


if __name__ == "__main__":
    main()
