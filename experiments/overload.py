"""Send a burst larger than the gateway admits and count what happens to each request."""
import asyncio
import collections
import json
import time

import aiohttp
import common


async def burst(url, size):
    async def one(session):
        start = time.monotonic()
        body = {"model": "qwen", "prompt": "Count to ten:", "max_tokens": 64, "temperature": 0}
        async with session.post(url + "/v1/completions", json=body) as r:
            await r.read()
            return r.status, time.monotonic() - start

    async with aiohttp.ClientSession() as session:
        return await asyncio.gather(*[one(session) for _ in range(size)])


def main():
    args = common.arguments("overload", __doc__)
    with common.gateway(args.url, *args.cfg["gateway_flags"]) as url:
        rows = asyncio.run(burst(url, args.cfg["burst"]))
    result = {"burst": args.cfg["burst"],
              "status_counts": dict(collections.Counter(s for s, _ in rows)),
              "slowest_ok_s": max(t for s, t in rows if s == 200),
              "slowest_refused_s": max((t for s, t in rows if s == 429), default=None)}
    print(json.dumps(result, indent=1))
    common.save(args, "overload", result)


if __name__ == "__main__":
    main()
