"""Kill vLLM under load with SIGKILL, start it again, and watch the gateway.

Starts and stops its own vLLM server, so nothing else should be using the port.
"""
import asyncio
import collections
import json
import os
import signal
import subprocess
import time

import common
import loadgen


def main():
    args = common.arguments("restart", __doc__, url=False)
    cfg = args.cfg
    port = common.free_port()
    vllm = f"http://127.0.0.1:{port}"
    events, rate, duration = {}, cfg["rate"], cfg["duration"]

    def start():
        process = subprocess.Popen(common.vllm_command(args.server["model"], port), stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, start_new_session=True)
        common.wait_http(vllm + "/health", process)
        return process

    processes = [start()]
    try:
        with common.gateway(vllm) as url:
            async def drive():
                load = asyncio.create_task(loadgen.run(url, "qwen", rate, duration, seed=cfg["seed"]))
                t0 = time.monotonic()
                await asyncio.sleep(cfg["kill_at_s"])
                os.killpg(processes[0].pid, signal.SIGKILL)  # the whole group: API and engine
                processes[0].wait()
                events["killed_at_s"] = time.monotonic() - t0
                await asyncio.sleep(2)
                processes.append(await asyncio.to_thread(start))
                events["healthy_again_at_s"] = time.monotonic() - t0
                return await load

            rows = asyncio.run(drive())
    finally:
        for process in processes:
            common.stop(process)
    killed, back = events["killed_at_s"], events["healthy_again_at_s"]
    spans = {"before kill": (0, killed), "server down": (killed, back), "after restart": (back, duration)}
    phases = []
    for name, (lo, hi) in spans.items():
        inside = [r for r in rows if lo <= r["at"] < hi]
        phases.append({"phase": name, "requests": len(inside),
                       "outcomes": dict(collections.Counter(
                           "ok" if r["ok"] else r["error"] or f"truncated {r['status']}" for r in inside)),
                       "failed_p50_s": loadgen.percentile([r["e2e"] for r in inside if not r["ok"]], 50)})
    first_ok = min((r["at"] for r in rows if r["ok"] and r["at"] >= back), default=None)
    result = {"rate_per_s": rate, **events,
              "seconds_from_healthy_to_first_success": None if first_ok is None else first_ok - back,
              "phases": phases}
    print(json.dumps(result, indent=1))
    common.save_raw(args, "restart", rows)
    common.save(args, "restart", result)


if __name__ == "__main__":
    main()
