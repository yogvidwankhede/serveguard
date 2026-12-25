"""`python -m serveguard` runs the gateway; `python -m serveguard keygen` makes an API key."""
import argparse
import asyncio
import ipaddress
import logging
import os
import signal
import sys

from aiohttp import web

from . import auth
from .config import Config, tunables
from .gateway import GATEWAY, create_app


def parse(argv, env):
    p = argparse.ArgumentParser(prog="serveguard", description="Gateway for a vLLM server")
    for name, kind, default in tunables():
        p.add_argument("--" + name.replace("_", "-"), type=kind,
                       default=env.get("SERVEGUARD_" + name.upper(), default),
                       help=f"default {default}")
    p.add_argument("--host", default=env.get("SERVEGUARD_HOST", "127.0.0.1"))
    p.add_argument("--port", type=int, default=env.get("SERVEGUARD_PORT", 8080))
    p.add_argument("--keys-file", default=env.get("SERVEGUARD_KEYS_FILE"),
                   help="JSON of {client: sha256 of key}")
    p.add_argument("--allow-unauthenticated", action="store_true",
                   default=env.get("SERVEGUARD_ALLOW_UNAUTHENTICATED") == "1",
                   help="permit a non-loopback --host with no keys")
    p.add_argument("--share-prefix-cache", action="store_true",
                   default=env.get("SERVEGUARD_SHARE_PREFIX_CACHE") == "1",
                   help="do not salt the vLLM prefix cache per client")
    a = p.parse_args(argv)
    keys = auth.load_keys(a.keys_file, env.get("SERVEGUARD_API_KEYS"))
    config = Config(**{name: getattr(a, name) for name, _, _ in tunables()},
                    keys=keys, upstream_api_key=env.get("SERVEGUARD_UPSTREAM_API_KEY"),
                    cache_salt_secret=env.get("SERVEGUARD_CACHE_SALT_SECRET"),
                    isolate_prefix_cache=not a.share_prefix_cache)
    config.upstream = config.upstream.rstrip("/")
    if not keys and not a.allow_unauthenticated and not is_loopback(a.host):
        p.error(f"refusing to listen on {a.host} without API keys "
                "(configure keys or pass --allow-unauthenticated)")
    return config, a.host, a.port


def is_loopback(host):
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return host == "localhost"


async def serve(config, host, port):
    app = create_app(config=config)
    # handler_cancellation: a client that disconnects aborts its upstream generation.
    runner = web.AppRunner(app, handler_cancellation=True, access_log=None, shutdown_timeout=1.0)
    await runner.setup()
    await web.TCPSite(runner, host, port).start()
    stop = asyncio.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    logging.getLogger("serveguard").info(
        '{"event": "listening", "host": "%s", "port": %d, "auth": %s}',
        host, port, "true" if config.keys else "false")
    await stop.wait()
    await app[GATEWAY].drain()
    await runner.cleanup()


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ["keygen"]:
        key = auth.generate_key()
        print(f"key (give to the client, shown once): {key}\nsha256 (put in keys file): {auth.digest(key)}")
        return
    config, host, port = parse(argv, os.environ)
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    asyncio.run(serve(config, host, port))


if __name__ == "__main__":
    main()
