"""Send a burst larger than the gateway admits and count what happens to each request."""
import asyncio
import collections
import json
import sys
import time

import aiohttp


async def main(url="http://127.0.0.1:8080", burst=64):
    async def one(session):
        start = time.monotonic()
        body = {"model": "qwen", "prompt": "Count to ten:", "max_tokens": 64, "temperature": 0}
        async with session.post(url + "/v1/completions", json=body) as r:
            await r.read()
            return r.status, time.monotonic() - start

    async with aiohttp.ClientSession() as session:
        rows = await asyncio.gather(*[one(session) for _ in range(burst)])
    counts = collections.Counter(s for s, _ in rows)
    result = {"burst": burst, "status_counts": dict(counts),
              "slowest_ok_s": max(t for s, t in rows if s == 200),
              "slowest_refused_s": max((t for s, t in rows if s == 429), default=None)}
    print(json.dumps(result, indent=1))
    with open("results/overload.json", "w") as f:
        json.dump(result, f, indent=1)


if __name__ == "__main__":
    asyncio.run(main(*sys.argv[1:2]))
