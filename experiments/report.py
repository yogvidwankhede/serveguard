"""Write the tables in README.md and docs/benchmarks.md from the committed results/.

    python experiments/report.py          # rewrite the generated blocks
    python experiments/report.py --check  # fail if any block no longer matches results/

A block is the text between <!-- gen:NAME --> and <!-- /gen -->. Prose outside blocks is by hand.
"""
import argparse
import gzip
import json
import math
import os
import random
import re
import statistics
import sys

from common import ROOT
from isolation import auc

PAGES = ("README.md", os.path.join("docs", "benchmarks.md"))
BLOCK = re.compile(r"(<!-- gen:(\w+) -->\n).*?(<!-- /gen -->)", re.S)


class Results:
    def __init__(self, directory=None):
        self.directory = directory or os.path.join(ROOT, "results")

    def __getitem__(self, name):
        with open(os.path.join(self.directory, name + ".json")) as f:
            return json.load(f)

    def raw(self, name):
        with gzip.open(os.path.join(self.directory, "raw", name + ".jsonl.gz"), "rt") as f:
            return [json.loads(line) for line in f]


def table(header, rows):
    lines = [header, ["---"] * len(header), *rows]
    return "".join("| " + " | ".join(str(cell) for cell in line) + " |\n" for line in lines)


def spread(values, form="{:.1f}", scale=1):
    """Median over repeats, with the lowest and highest repeat."""
    values = [v * scale for v in values if v is not None]
    if not values:
        return "n/a"
    low, high = form.format(min(values)), form.format(max(values))
    middle = form.format(statistics.median(values))
    return middle if low == high else f"{middle} ({low}–{high})"


def wilson(successes, n, z=1.96):
    """95% interval for a proportion."""
    p = successes / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / (1 + z * z / n)
    return max(0.0, centre - half), min(1.0, centre + half)


def auc_interval(hits, misses, rounds=2000, seed=0):
    """Bootstrap over trials; a trial's hit and miss stay together."""
    r, pairs, values = random.Random(seed), list(zip(hits, misses, strict=True)), []
    for _ in range(rounds):
        sample = r.choices(pairs, k=len(pairs))
        values.append(auc([h for h, _ in sample], [m for _, m in sample]))
    values.sort()
    return values[int(0.025 * rounds)], values[int(0.975 * rounds)]


def breaker(results):
    runs = results["breaker"]["runs"]
    rows = []
    for setup in dict.fromkeys(x["setup"] for x in runs):
        mine = [x for x in runs if x["setup"] == setup]
        rows.append([setup, spread([x["ok"] / x["requests"] for x in mine], scale=100),
                     spread([x["upstream_during_faults"] for x in mine], "{:.0f}"),
                     spread([x["refused_after_recovery"] for x in mine], "{:.0f}"),
                     spread([x["hang_failure_p50_s"] for x in mine], "{:.0f}", scale=1000)])
    return table(["Setup", "Succeeded, %", "Sent to a failing upstream", "Refused after recovery",
                  "p50 time to fail during a hang, ms"], rows)


def meta(results):
    names = ("overhead", "chaos", "breaker", "curves", "isolation", "fairness", "waste", "restart",
             "overload", "prefix", "quantization")
    rows = []
    for name in names:
        m = results[name]["meta"]
        rows.append([f"`{name}`", m["date"], m["chip"], m["python"], m["vllm"] or "not used",
                     f"`{m['commit']}`"])
    return table(["Experiment", "Date", "Chip", "Python", "vLLM", "Commit"], rows)


def overhead(results):
    data, rows = results["overhead"], []
    for row in data["latency"]:
        for metric, label in (("first_byte_ms", "first byte"), ("total_ms", "whole response")):
            m = row[metric]
            low, high = m["added_median_ci95"]
            rows.append(["streaming" if row["stream"] else "non-streaming", label,
                         f"{m['direct_p50']:.2f}", f"{m['added_median']:.2f} ({low:.2f}–{high:.2f})",
                         f"{m['added_p99_of_pairs']:.2f}"])
    out = table(["Request", "Timed to", "Direct p50, ms", "Added median, ms (95% CI)",
                 "Added p99, ms"], rows)
    out += f"\n{data['latency'][0]['pairs']} alternating pairs per row.\n\n"
    rows = []
    for target in ("direct", "gateway"):
        group = [r for r in data["throughput"] if r["target"] == target]
        rows.append([target, spread([r["requests_per_s"] for r in group], "{:.0f}")])
    concurrency = data["throughput"][0]["concurrency"]
    return out + table([f"Closed loop, {concurrency} concurrent", "Requests/s, median (range)"], rows)


def curves(results):
    data, rows = results["curves"], []
    for setup, rate in dict.fromkeys((r["setup"], r["rate"]) for r in data["runs"]):
        g = [r for r in data["runs"] if r["setup"] == setup and r["rate"] == rate]
        rows.append([setup, rate, spread([r["goodput_per_s"] for r in g]),
                     spread([r["slo_attainment_of_ok"] for r in g], "{:.0f}", 100),
                     spread([r["ttft_p95_s"] for r in g], "{:.2f}"),
                     spread([r["e2e_p95_s"] for r in g], "{:.2f}"),
                     spread([r["refused_429"] for r in g], "{:.0f}"),
                     spread([r["failed"] for r in g], "{:.0f}")])
    rows.sort(key=lambda r: (r[1], r[0]))
    return table(["Setup", "Offered req/s", "Goodput req/s", "Within SLO, % of admitted",
                  "p95 TTFT s", "p95 end-to-end s", "Refused", "Failed"], rows)


def isolation(results):
    data, raw, rows = results["isolation"], results.raw("isolation"), []
    for run in data["runs"]:
        group = [r for r in raw if r["setup"] == run["setup"]]
        low, high = auc_interval([r["hit_ttft_ms"] for r in group], [r["miss_ttft_ms"] for r in group])
        rows.append([run["setup"], run["trials"], f"{run['hit_ttft_ms_p50']:.1f}",
                     f"{run['miss_ttft_ms_p50']:.1f}", f"{run['auc']:.2f} ({low:.2f}–{high:.2f})"])
    return table(["Cache", "Trials", "Hit p50 TTFT, ms", "Miss p50 TTFT, ms",
                  "Attacker AUC (95% CI)"], rows)


def fairness(results):
    data, rows = results["fairness"], []
    for setup in dict.fromkeys(r["setup"] for r in data["runs"]):
        g = [r for r in data["runs"] if r["setup"] == setup]
        polite, greedy = [r["polite"] for r in g], [r["greedy"] for r in g]
        rows.append([setup, spread([p["ok"] / p["arrivals"] for p in polite], "{:.0f}", 100),
                     spread([p["e2e_p95_s"] for p in polite], "{:.2f}"),
                     spread([p["goodput_per_s"] for p in polite]),
                     spread([p["goodput_per_s"] for p in greedy])])
    return table(["Setup", "Polite client served, %", "Polite p95 end-to-end s",
                  "Polite goodput req/s", "Greedy goodput req/s"], rows)


def waste(results):
    rows = [[r["gateway"], r["case"], r.get("status", "client gave up"), f"{r['tokens_generated']:.0f}",
             f"{r['busy_s']:.1f}"] for r in results["waste"]["runs"]]
    return table(["Gateway", "Case", "Status", "Tokens generated", "Server busy, s"], rows)


def outcomes(counts):
    return ", ".join(f"{v} {k}" for k, v in sorted(counts.items(), key=lambda kv: -kv[1]))


def chaos(results):
    runs = results["chaos"]["runs"]
    by = {r["setup"]: r for r in runs}
    rows = []
    for i, phase in enumerate(by["resilience on"]["phases"]):
        row = [phase["phase"]]
        for setup in ("resilience on", "resilience off"):
            p = by[setup]["phases"][i]
            seen = "n/a" if p["upstream_received"] is None else p["upstream_received"]
            row += [outcomes(p["outcomes"]), seen]
        rows.append(row)
    out = table(["Phase", "Resilience on: client outcomes", "Upstream got", "Resilience off: client outcomes",
                 "Upstream got"], rows)
    totals = []
    for run in runs:
        ok = sum(p["outcomes"].get("ok", 0) for p in run["phases"])
        n = sum(p["requests"] for p in run["phases"])
        totals.append([run["setup"], f"{ok} of {n} ({100 * ok / n:.1f}%)", f"{run['retries']:.0f}"])
    return out + "\n" + table(["Setup", "Succeeded", "Retries"], totals)


def restart(results):
    d = results["restart"]
    rows = [[p["phase"], p["requests"], outcomes(p["outcomes"]),
             "n/a" if p["failed_p50_s"] is None else f"{p['failed_p50_s'] * 1000:.0f}"]
            for p in d["phases"]]
    first = d["seconds_from_healthy_to_first_success"]
    return table(["Phase", "Requests", "Outcomes", "p50 time to failure, ms"], rows) + (
        f"\n{d['rate_per_s']} req/s. Killed at {d['killed_at_s']:.1f} s, healthy again at "
        f"{d['healthy_again_at_s']:.1f} s, first success "
        + ("never.\n" if first is None else f"{first:.1f} s after that.\n"))


def overload(results):
    d = results["overload"]
    counts = d["status_counts"]
    refused = d["slowest_refused_s"]
    return table(["Burst", "200", "429", "Slowest refusal, ms"],
                 [[d["burst"], counts.get("200", 0), counts.get("429", 0),
                   "n/a" if refused is None else f"{refused * 1000:.0f}"]])


def prefix(results):
    runs, rows = results["prefix"]["runs"], []
    for shared in (True, False):
        for concurrency in (1, 4, 16):
            cells = ["shared" if shared else "unique", concurrency]
            for key, form, scale in (("requests_per_s", "{:.1f}", 1), ("ttft_p50_s", "{:.0f}", 1000)):
                for cache in ("off", "on"):
                    cells.append(spread([r[key] for r in runs[cache] if r["shared_prefix"] == shared
                                         and r["concurrency"] == concurrency], form, scale))
            rows.append(cells)
    return table(["Prefix", "Concurrency", "Req/s, cache off", "Req/s, cache on",
                  "p50 TTFT ms, off", "p50 TTFT ms, on"], rows)


def quantization(results):
    d, rows = results["quantization"], []
    for label, key in (("BF16", "accuracy_a"), ("4-bit", "accuracy_b")):
        correct = round(d[key] * d["n"])
        low, high = wilson(correct, d["n"])
        accuracy = f"{100 * d[key]:.0f}% ({100 * low:.0f}–{100 * high:.0f})"
        rows.append([label, f"{correct} of {d['n']}", accuracy])
    return table(["Weights", "Correct", "Accuracy (95% Wilson)"], rows) + (
        f"\n{d['answers_lost']} answers lost, {d['answers_gained']} gained. "
        f"Identical completions: {100 * d['identical_text']:.0f}%.\n")


BLOCKS = {f.__name__: f for f in (meta, overhead, curves, isolation, fairness, waste, chaos, breaker, restart,
                                  overload, prefix, quantization)}


def render(text, results):
    return BLOCK.sub(lambda m: m[1] + BLOCKS[m[2]](results) + m[3], text)


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--check", action="store_true")
    a = p.parse_args()
    stale = []
    for page in PAGES:
        path = os.path.join(ROOT, page)
        with open(path) as f:
            old = f.read()
        new = render(old, Results())
        if new != old:
            stale.append(page)
            if not a.check:
                with open(path, "w") as f:
                    f.write(new)
    if a.check and stale:
        sys.exit("out of date with results/: " + ", ".join(stale))


if __name__ == "__main__":
    main()
