#!/usr/bin/env python
"""Drive a running deployment: auth, light load, model outage and recovery, drain on SIGTERM.

    python scripts/stack_test.py            # the compose.yaml stack (needs Docker)
    python scripts/stack_test.py --local    # the same checks on two local processes

This checks behaviour, not speed: the model is a stand-in and the load is light.
"""
import argparse
import asyncio
import json
import os
import pathlib
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "experiments"))
import common  # noqa: E402
import loadgen  # noqa: E402


class Compose:
    def __init__(self, key):
        self.url = f"http://127.0.0.1:{os.environ.get('PORT', '8080')}"
        self.env = {**os.environ, "SERVEGUARD_API_KEYS": f"smoke:{key}"}

    def run(self, *args, capture=False):
        return subprocess.run(["docker", "compose", *args], cwd=ROOT, env=self.env, check=True,
                              text=True, capture_output=capture).stdout

    def up(self):
        self.run("up", "--build", "--wait", "--wait-timeout", "120")

    def stop_model(self):
        self.run("stop", "model")

    def start_model(self):
        self.run("start", "model")

    def stop_gateway(self):
        """SIGTERM, wait, and return the exit code."""
        self.run("stop", "gateway")
        container = self.run("ps", "--all", "--quiet", "gateway", capture=True).strip()
        return int(subprocess.check_output(
            ["docker", "inspect", container, "--format", "{{.State.ExitCode}}"], text=True))

    def down(self, failed):
        if failed:
            self.run("logs", "--tail", "100")
        self.run("down", "--volumes")


class Local:
    def __init__(self, key):
        self.upstream_port, port = common.free_port(), common.free_port()
        self.url = f"http://127.0.0.1:{port}"
        self.args = [sys.executable, "-m", "serveguard", "--port", str(port),
                     "--upstream", f"http://127.0.0.1:{self.upstream_port}"]
        self.env = {**os.environ, "SERVEGUARD_API_KEYS": f"smoke:{key}"}
        self.model = self.gateway = None

    def start_model(self):
        self.model = subprocess.Popen(
            [sys.executable, "experiments/fake_upstream.py", "--port", str(self.upstream_port),
             "--chunk-delay", "0.03", "--capacity", "64"], cwd=ROOT)
        common.wait_http(f"http://127.0.0.1:{self.upstream_port}/health", self.model)

    def stop_model(self):
        common.stop(self.model)

    def up(self):
        self.start_model()
        self.gateway = subprocess.Popen(self.args, cwd=ROOT, env=self.env, stderr=subprocess.DEVNULL)
        common.wait_http(self.url + "/readyz", self.gateway)

    def stop_gateway(self):
        self.gateway.terminate()
        return self.gateway.wait(60)

    def down(self, failed):
        for process in (self.gateway, self.model):
            if process:
                common.stop(process)


def status(url, key=None, body=None):
    """HTTP status and, for a JSON error reply, its type."""
    headers = {"Authorization": f"Bearer {key}"} if key else {}
    data = None if body is None else json.dumps(body).encode()
    try:
        with urllib.request.urlopen(urllib.request.Request(url, data, headers), timeout=15) as r:
            return r.status, None
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.load(e)["error"]["type"]
        except (ValueError, KeyError, TypeError):
            return e.code, None


def wait_status(url, wanted, timeout=60, **request):
    start = time.monotonic()
    while time.monotonic() - start < timeout:
        try:
            if status(url, **request)[0] == wanted:
                return time.monotonic() - start
        except OSError:
            pass
        time.sleep(0.25)
    raise AssertionError(f"{url} did not answer {wanted} within {timeout} s")


def check(condition, message):
    if not condition:
        raise AssertionError(message)
    print("ok:", message, flush=True)


async def drain_under_load(stack, key, n=8):
    """Start n requests, send SIGTERM while they run, and see that every one completes."""
    headers = {"Authorization": f"Bearer {key}"}
    body = {"model": "qwen", "prompt": "x", "max_tokens": 32, "stream": True}
    async with loadgen.aiohttp.ClientSession() as session:
        sent = [asyncio.create_task(loadgen.send(session, stack.url, body, headers, time.monotonic()))
                for _ in range(n)]
        await asyncio.sleep(0.4)
        unfinished = sum(not t.done() for t in sent)
        code = await asyncio.to_thread(stack.stop_gateway)
        return unfinished, await asyncio.gather(*sent), code


def scenario(stack, key, rate, duration):
    completions = stack.url + "/v1/completions"
    body = {"model": "qwen", "prompt": "hi", "max_tokens": 8}
    request = {"key": key, "body": body}
    report = {}

    check(status(stack.url + "/healthz")[0] == 200, "liveness answers 200")
    check(status(stack.url + "/readyz")[0] == 200, "readiness answers 200")
    check(status(completions, body=body)[0] == 401, "a request without a key is refused")
    check(status(completions, **request)[0] == 200, "a request with a key is served")

    rows = asyncio.run(loadgen.run(stack.url, "qwen", rate, duration, seed=1,
                                   headers={"Authorization": f"Bearer {key}"}))
    load = report["load"] = loadgen.summarize(rows, duration)
    print(json.dumps(load), flush=True)
    check(load["ok"] == load["arrivals"], f"all {load['arrivals']} smoke-load requests succeeded")
    check(load["slo_attainment_of_ok"] >= 0.95, "at least 95% met the latency objective")

    stack.stop_model()
    wait_status(stack.url + "/readyz", 503)
    check(status(stack.url + "/healthz")[0] == 200, "model down: still live, not ready")
    outage = [status(completions, **request) for _ in range(30)]
    check(all(code in (502, 503, 504) for code, _ in outage), "model down: requests fail with 5xx")
    check(outage[-1] == (503, "circuit_open"), "model down: the circuit breaker opened")

    stack.start_model()
    report["recovery_s"] = round(wait_status(completions, 200, **request), 2)
    check(True, f"recovered without restarting the gateway, {report['recovery_s']} s after the model")

    unfinished, rows, code = asyncio.run(drain_under_load(stack, key))
    check(unfinished > 0, f"{unfinished} requests were running at SIGTERM")
    check(all(r["ok"] for r in rows), "every one of them completed")
    check(code == 0, "the gateway exited 0")
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--local", action="store_true", help="processes instead of containers")
    p.add_argument("--rate", type=float, default=8, help="smoke load, requests per second")
    p.add_argument("--duration", type=float, default=15)
    p.add_argument("--report", help="write the measurements to this JSON file")
    a = p.parse_args()
    key = secrets.token_urlsafe(24)
    stack = (Local if a.local else Compose)(key)
    failed = True
    try:
        stack.up()
        report = scenario(stack, key, a.rate, a.duration)
        failed = False
    finally:
        stack.down(failed)
    if a.report:
        pathlib.Path(a.report).write_text(json.dumps(report, indent=1) + "\n")


if __name__ == "__main__":
    main()
