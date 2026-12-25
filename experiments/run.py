"""Reproduce the measurements. Starts and stops its own model server for the parts that need one.

    python experiments/run.py smoke                 # no model, about a minute
    python experiments/run.py all --out runs/mine   # everything, about an hour
    python experiments/run.py curves isolation --config my.toml
"""
import argparse
import os
import subprocess
import sys
import tomllib

import common

NO_MODEL = ("overhead", "chaos")
NEEDS_SERVER = ("overload", "isolation", "waste", "fairness", "curves")
EXPERIMENTS = (*NO_MODEL, "prefix", "quantization", *NEEDS_SERVER, "restart")


def script(name, *args):
    subprocess.run([sys.executable, os.path.join("experiments", name + ".py"), *args],
                   cwd=common.ROOT, check=True)


def server(model, *flags, log):
    port = common.free_port()
    url = f"http://127.0.0.1:{port}"
    return url, common.child(common.vllm_command(model, port, *flags), url + "/health", log=log)


def prefix(config, out, log):
    """Prefix caching off and on, one server each."""
    for label, flags in (("off", ["--no-enable-prefix-caching"]), ("on", [])):
        url, context = server(config["server"]["model"], *flags, log=log)
        with context:
            c = config["prefix"]
            script("bench", "--url", url, "--model", "qwen", "--requests", str(c["requests"]),
                   "--repeats", str(c["repeats"]), "--max-tokens", str(c["max_tokens"]),
                   "--out", os.path.join(out, f"bench_prefix_{label}.json"))


def quantization(config, out, log):
    """Answers from full-precision and 4-bit weights to the same questions."""
    files = []
    for label, model in (("bf16", config["server"]["model"]), ("4bit", config["server"]["quantized_model"])):
        url, context = server(model, log=log)
        with context:
            files.append(os.path.join(out, f"outputs_{label}.json"))
            script("outputs", "save", "--url", url, "--out", files[-1])
    with open(os.path.join(out, "quantization.json"), "w") as f:
        subprocess.run([sys.executable, "experiments/outputs.py", "compare", *files],
                       cwd=common.ROOT, check=True, stdout=f)


def main():
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("names", nargs="+", choices=[*EXPERIMENTS, "all", "smoke"])
    p.add_argument("--config", default=common.CONFIG)
    p.add_argument("--out", default="runs/latest")
    a = p.parse_args()
    with open(a.config, "rb") as f:
        config = tomllib.load(f)
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    log = os.path.join(out, "vllm.log")
    shared = ["--config", os.path.abspath(a.config), "--out", out]
    names = list(a.names)
    if "all" in names:
        names = list(EXPERIMENTS)
    if "smoke" in names:
        names = list(NO_MODEL)
    for name in names:
        print(f"== {name}", flush=True)
        if name in NO_MODEL or name == "restart":
            script(name, *shared)
        elif name == "prefix":
            prefix(config, out, log)
        elif name == "quantization":
            quantization(config, out, log)
        else:  # a fresh server each time, so no experiment sees another's cached prompts
            url, context = server(config["server"]["model"], log=log)
            with context:
                script(name, "--url", url, *shared)
        if name == "curves":
            try:
                script("plot", os.path.join(out, "curves.json"), os.path.join(out, "curves.svg"))
            except subprocess.CalledProcessError:
                print("plot skipped: install matplotlib (pip install -e '.[experiments]')")


if __name__ == "__main__":
    main()
