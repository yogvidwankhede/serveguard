"""Can one tenant tell from timing that another recently sent a prompt?

The victim sends a secret prompt. The attacker, with its own key, sends the same prompt (hit
guess) or an equally long one nobody sent (miss), and times the first token. AUC 0.5 means
the two cannot be told apart; 1.0 means perfectly. Needs vLLM with prefix caching (--url).
"""
import asyncio
import json
import random
import statistics

import aiohttp
import common
import loadgen

KEYS = {"SERVEGUARD_API_KEYS": "victim:victim-key,attacker:attacker-key"}


def auc(hits, misses):
    """Probability that a random hit is faster than a random miss."""
    wins = sum((h < m) + 0.5 * (h == m) for h in hits for m in misses)
    return wins / (len(hits) * len(misses))


async def trial(url, trials, seed, label):
    hits, misses = [], []
    order = random.Random(seed)
    async with aiohttp.ClientSession() as session:
        async def ttft(who, text):
            body = {"model": "qwen", "prompt": text, "max_tokens": 2, "temperature": 0, "stream": True,
                    "ignore_eos": True}
            row = await loadgen.send(session, url, body, {"Authorization": f"Bearer {who}-key"},
                                     asyncio.get_running_loop().time())
            if not row["ok"] or row["ttft"] is None:
                raise RuntimeError(f"request failed: {row}")
            return row["ttft"] * 1000

        for i in range(10):
            await ttft("attacker", loadgen.prompt(f"{label}-{seed}-warm-{i}"))
        for i in range(trials):
            secret = loadgen.prompt(f"{label}-{seed}-secret-{i}")
            await ttft("victim", secret)
            guesses = [(hits, secret), (misses, loadgen.prompt(f"{label}-{seed}-never-sent-{i}"))]
            order.shuffle(guesses)
            for bucket, text in guesses:
                bucket.append(await ttft("attacker", text))
    return hits, misses


def main():
    args = common.arguments("isolation", __doc__)
    results, raw = [], []
    for name, flags in (("shared cache", ("--share-prefix-cache",)), ("salted per client", ())):
        # Victim and attacker take the identical path apart from the salt.
        with common.gateway(args.url, *flags, env=KEYS) as url:
            hits, misses = asyncio.run(trial(url, args.cfg["trials"], args.cfg["seed"], name))
        row = {"setup": name, "trials": args.cfg["trials"], "auc": auc(hits, misses),
               "hit_ttft_ms_p50": statistics.median(hits), "miss_ttft_ms_p50": statistics.median(misses)}
        results.append(row)
        raw += [{"setup": name, "trial": i, "hit_ttft_ms": h, "miss_ttft_ms": m}
                for i, (h, m) in enumerate(zip(hits, misses, strict=True))]
        print(json.dumps(row), flush=True)
    common.save_raw(args, "isolation", raw)
    common.save(args, "isolation", {"runs": results})


if __name__ == "__main__":
    main()
