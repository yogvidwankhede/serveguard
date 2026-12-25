"""Latency and goodput against offered load: vLLM called directly and through the gateway.

Needs a running vLLM server (--url), freshly started so that no prompt is already cached.
"""
import asyncio
import json
import statistics
import time

import common
import loadgen

KEYS = ("goodput_per_s", "ttft_p95_s", "e2e_p95_s", "slo_attainment_of_ok", "ok", "arrivals",
        "refused_429", "failed", "refusal_p99_s")


def median_rows(runs):
    """One row per setup and rate: the median over repeats."""
    out = []
    for setup, rate in dict.fromkeys((r["setup"], r["rate"]) for r in runs):
        group = [r for r in runs if r["setup"] == setup and r["rate"] == rate]
        row = {"setup": setup, "rate": rate}
        for key in KEYS:
            values = [r[key] for r in group if r[key] is not None]
            row[key] = statistics.median(values) if values else None
        out.append(row)
    return out


def main():
    args = common.arguments("curves", __doc__)
    cfg = args.cfg
    asyncio.run(loadgen.run(args.url, "qwen", 4, 10, seed=cfg["seed"] - 1))  # warm-up, discarded
    runs, raw = [], []
    for repeat in range(cfg["repeats"]):
        for index, rate in enumerate(cfg["rates"]):
            seed = cfg["seed"] + 1000 * repeat + index
            for setup in cfg["setups"]:
                # Same arrival times for every setup; a different prompt prefix for each.
                def body(i, seed=seed, name=setup["name"]):
                    return {"prompt": loadgen.prompt(f"{seed}-{name}-{i}")}

                def drive(url, rate=rate, seed=seed, body=body):
                    return asyncio.run(loadgen.run(url, "qwen", rate, cfg["duration"], seed,
                                                   make_body=body))

                if "flags" not in setup:
                    rows = drive(args.url)
                else:
                    with common.gateway(args.url, *setup["flags"]) as url:
                        rows = drive(url)
                tag = {"setup": setup["name"], "rate": rate, "repeat": repeat}
                runs.append({**tag, **loadgen.summarize(rows, cfg["duration"])})
                raw += [{**tag, **row} for row in rows]
                print(json.dumps(runs[-1]), flush=True)
                common.save(args, "curves", {"medians": median_rows(runs), "runs": runs})
                time.sleep(3)
    common.save_raw(args, "curves", raw)


if __name__ == "__main__":
    main()
