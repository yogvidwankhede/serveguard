"""A greedy client floods the gateway while a polite one sends 2 requests/s. Needs vLLM (--url)."""
import argparse
import asyncio
import json

import common
import loadgen

KEYS = {"SERVEGUARD_API_KEYS": "greedy:greedy-key,polite:polite-key"}
SETUPS = {"no per-client limit": (), "max 6 per client": ("--max-per-client", "6"),
          "6 req/s per client": ("--requests-per-s", "6")}


async def both(url, duration, seed, label):
    def who(name, rate):
        return loadgen.run(url, "qwen", rate, duration, seed, headers={"Authorization": f"Bearer {name}-key"},
                           make_body=lambda i: {"prompt": loadgen.prompt(f"{label}-{name}-{seed}-{i}")})

    greedy, polite = await asyncio.gather(who("greedy", 30), who("polite", 2))
    return {"greedy": loadgen.summarize(greedy, duration), "polite": loadgen.summarize(polite, duration)}


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--duration", type=float, default=30)
    p.add_argument("--repeats", type=int, default=3)
    a = p.parse_args()
    runs = []
    for repeat in range(a.repeats):
        for name, flags in SETUPS.items():
            with common.gateway(a.url, "--max-in-flight", "8", "--max-queued", "8", *flags, env=KEYS) as url:
                # Same arrival times for every setup; different prompts.
                result = asyncio.run(both(url, a.duration, 500 + repeat, name))
            runs.append({"setup": name, "repeat": repeat, **result})
            p_ = result["polite"]
            print(json.dumps({"setup": name, "polite_ok": p_["ok"], "polite_arrivals": p_["arrivals"],
                              "polite_e2e_p95_s": p_["e2e_p95_s"],
                              "greedy_goodput": result["greedy"]["goodput_per_s"]}), flush=True)
    common.save("results/fairness.json", {"duration_s": a.duration, "runs": runs})


if __name__ == "__main__":
    main()
