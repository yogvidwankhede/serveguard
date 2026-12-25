"""A greedy client floods the gateway while a polite one sends 2 requests/s. Needs vLLM (--url)."""
import asyncio
import json

import common
import loadgen

KEYS = {"SERVEGUARD_API_KEYS": "greedy:greedy-key,polite:polite-key"}


async def both(url, cfg, seed, label):
    def who(name, rate):
        return loadgen.run(url, "qwen", rate, cfg["duration"], seed,
                           headers={"Authorization": f"Bearer {name}-key"},
                           make_body=lambda i: {"prompt": loadgen.prompt(f"{label}-{name}-{seed}-{i}")})

    return await asyncio.gather(who("greedy", cfg["greedy_rate"]), who("polite", cfg["polite_rate"]))


def main():
    args = common.arguments("fairness", __doc__)
    cfg, runs, raw = args.cfg, [], []
    for repeat in range(cfg["repeats"]):
        for setup in cfg["setups"]:
            name, flags = setup["name"], [*cfg["gateway_flags"], *setup["flags"]]
            with common.gateway(args.url, *flags, env=KEYS) as url:
                # Same arrival times for every setup; different prompts.
                greedy, polite = asyncio.run(both(url, cfg, cfg["seed"] + repeat, name))
            tag = {"setup": name, "repeat": repeat}
            raw += [{**tag, "client": client, **row}
                    for client, rows in (("greedy", greedy), ("polite", polite)) for row in rows]
            runs.append({**tag, "greedy": loadgen.summarize(greedy, cfg["duration"]),
                         "polite": loadgen.summarize(polite, cfg["duration"])})
            p = runs[-1]["polite"]
            print(json.dumps({**tag, "polite_ok": p["ok"], "polite_arrivals": p["arrivals"],
                              "polite_e2e_p95_s": p["e2e_p95_s"],
                              "greedy_goodput": runs[-1]["greedy"]["goodput_per_s"]}), flush=True)
    common.save_raw(args, "fairness", raw)
    common.save(args, "fairness", {"runs": runs})


if __name__ == "__main__":
    main()
