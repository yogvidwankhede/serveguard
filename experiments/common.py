"""Start and stop the processes an experiment needs, and record what it ran on."""
import argparse
import contextlib
import gzip
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import tomllib
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG = os.path.join(ROOT, "experiments", "config.toml")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_http(url, process, timeout=300):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if process.poll() is not None:
            raise RuntimeError(f"process exited with {process.returncode} before serving {url}")
        with contextlib.suppress(OSError):
            urllib.request.urlopen(url, timeout=2).close()
            return
        time.sleep(0.2)
    raise RuntimeError(f"nothing answered at {url}")


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(60)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


@contextlib.contextmanager
def child(args, health_url, log=None, cwd=ROOT, env=None):
    out = open(log, "a") if log else subprocess.DEVNULL
    process = subprocess.Popen(args, cwd=cwd, stdout=out, stderr=subprocess.STDOUT,
                               env={**os.environ, **(env or {})})
    try:
        wait_http(health_url, process)
        yield process
    finally:
        stop(process)


@contextlib.contextmanager
def gateway(upstream, *flags, env=None, cwd=ROOT, module="serveguard", log=None):
    port = free_port()
    url = f"http://127.0.0.1:{port}"
    args = [sys.executable, "-m", module, "--upstream", upstream, "--port", str(port), *flags]
    with child(args, url + "/healthz", log=log, cwd=cwd, env=env):
        yield url


@contextlib.contextmanager
def fake_upstream(*flags, port=None):
    port = port or free_port()
    url = f"http://127.0.0.1:{port}"
    args = [sys.executable, "experiments/fake_upstream.py", "--port", str(port), *flags]
    with child(args, url + "/health") as process:
        yield url, process


def arguments(section, description, url=True):
    """Common flags, and the experiment's section of the config file as a dict."""
    p = argparse.ArgumentParser(description=description.splitlines()[0])
    p.add_argument("--config", default=CONFIG)
    p.add_argument("--out", default="runs/latest", help="directory for results (committed: results)")
    if url:
        p.add_argument("--url", default="http://127.0.0.1:8000", help="model server")
    a = p.parse_args()
    a.out = os.path.abspath(a.out)
    with open(a.config, "rb") as f:
        config = tomllib.load(f)
    a.server, a.cfg = config["server"], config.get(section, {})
    return a


def vllm_command(model, port, *flags):
    return [shutil.which("vllm") or "vllm", "serve", model, "--served-model-name", "qwen",
            "--port", str(port), *flags]


def _output(*command):
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        return subprocess.check_output(command, text=True, stderr=subprocess.DEVNULL, cwd=ROOT).strip()
    return None


def metadata():
    meta = {"date": time.strftime("%Y-%m-%d"), "machine": platform.machine(),
            "python": platform.python_version(), "commit": _output("git", "rev-parse", "--short", "HEAD"),
            "chip": _output("sysctl", "-n", "machdep.cpu.brand_string")}
    version = _output(shutil.which("vllm") or "vllm", "--version")
    meta["vllm"] = version.splitlines()[-1] if version else None
    return meta


def save(args, name, data):
    """Write <out>/<name>.json with what produced it."""
    os.makedirs(args.out, exist_ok=True)
    with open(os.path.join(args.out, name + ".json"), "w") as f:
        json.dump({"meta": {**metadata(), "config": args.cfg}, **data}, f, indent=1)
        f.write("\n")


def save_raw(args, name, rows):
    """One JSON object per request, so results can be re-analysed without re-running."""
    os.makedirs(os.path.join(args.out, "raw"), exist_ok=True)
    with gzip.open(os.path.join(args.out, "raw", name + ".jsonl.gz"), "wt") as f:
        for row in rows:
            f.write(json.dumps(row) + "\n")


def scrape(url, name):
    """Sum of a Prometheus sample across label sets."""
    text = urllib.request.urlopen(url + "/metrics", timeout=10).read().decode()
    return sum(float(line.rsplit(" ", 1)[1]) for line in text.splitlines()
               if line.startswith((name + " ", name + "{")))
