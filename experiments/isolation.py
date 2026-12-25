"""Can one tenant tell from timing that another recently sent a prompt?

The victim sends a secret prompt. The attacker, with its own key, sends the same prompt (hit
guess) or an equally long one nobody sent (miss), and times the first token. AUC 0.5 means
the two cannot be told apart; 1.0 means perfectly. Needs vLLM with prefix caching (--url).
"""
import argparse
import asyncio
import json
import random
import statistics
import uuid

import aiohttp
import common
import loadgen

KEYS = {"SERVEGUARD_API_KEYS": "victim:victim-key,attacker:attacker-key"}


def auc(hits, misses):
    """Probability that a random hit is faster than a random miss."""
    wins = sum((h < m) + 0.5 * (h == m) for h in hits for m in misses)
    return wins / (len(hits) * len(misses))


async def trial(url, trials):
    hits, misses = [], []
    order = random.Random(3)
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
            await ttft("attacker", loadgen.prompt(f"warm-{uuid.uuid4()}-{i}"))
        for _ in range(trials):
            secret = loadgen.prompt(uuid.uuid4().hex)
            await ttft("victim", secret)
            guesses = [(hits, secret), (misses, loadgen.prompt(uuid.uuid4().hex))]
            order.shuffle(guesses)
            for bucket, text in guesses:
                bucket.append(await ttft("attacker", text))
    return hits, misses


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--url", default="http://127.0.0.1:8000")
    p.add_argument("--trials", type=int, default=100)
    a = p.parse_args()
    results = []
    for name, flags in (("shared cache", ("--share-prefix-cache",)), ("salted per client", ())):
        # Victim and attacker take the identical path apart from the salt.
        with common.gateway(a.url, *flags, env=KEYS) as url:
            hits, misses = asyncio.run(trial(url, a.trials))
        row = {"setup": name, "trials": a.trials, "auc": auc(hits, misses),
               "hit_ttft_ms_p50": statistics.median(hits), "miss_ttft_ms_p50": statistics.median(misses),
               "hit_ttft_ms": hits, "miss_ttft_ms": misses}
        results.append(row)
        print(json.dumps({k: v for k, v in row.items() if not isinstance(v, list)}), flush=True)
    common.save("results/isolation.json", {"runs": results})


if __name__ == "__main__":
    main()
