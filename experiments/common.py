"""Start and stop the processes an experiment needs, and record what it ran on."""
import contextlib
import json
import os
import platform
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODEL = "Qwen/Qwen3-0.6B"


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


def vllm_command(port):
    return [shutil.which("vllm") or "vllm", "serve", MODEL, "--served-model-name", "qwen",
            "--port", str(port)]


def save(path, data):
    meta = {"date": time.strftime("%Y-%m-%d"), "machine": platform.machine(),
            "python": platform.python_version()}
    with contextlib.suppress(OSError, subprocess.SubprocessError):
        meta["chip"] = subprocess.check_output(
            ["sysctl", "-n", "machdep.cpu.brand_string"], text=True).strip()
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w") as f:
        json.dump({"meta": meta, **data}, f, indent=1)
        f.write("\n")


def scrape(url, name):
    """Sum of a Prometheus sample across label sets."""
    text = urllib.request.urlopen(url + "/metrics", timeout=10).read().decode()
    return sum(float(line.rsplit(" ", 1)[1]) for line in text.splitlines()
               if line.startswith((name + " ", name + "{")))
