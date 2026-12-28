"""What the circuit breaker's cooldown buys and costs, on the fault schedule of chaos.py.

Every fault in that schedule is total: nothing can succeed while it lasts. So a breaker cannot
add successful requests there; it can spare the failing upstream and fail fast, and it loses the
requests it still refuses after recovery. This measures both sides for several cooldowns.
"""

import chaos
import common

OFF = ("--max-retries", "0", "--breaker-min-volume", "1000000")


def summarize(rows, received):
    """One run: successes, load on a failing upstream, refusals after it recovered."""
    out = {"requests": len(rows), "ok": sum(r["ok"] for r in rows), "upstream_during_faults": 0,
           "refused_after_recovery": 0}
    hang_failures, at = [], 0
    for (name, mode, seconds), seen in zip(chaos.PHASES, received, strict=True):
        inside = [r for r in rows if at <= r["at"] < at + seconds]
        if mode == "ok":
            out["refused_after_recovery"] += sum(r["error"] == "circuit_open" for r in inside)
        elif seen is not None:  # a killed upstream receives nothing
            out["upstream_during_faults"] += seen
        if name == "hang":
            hang_failures = [r["e2e"] for r in inside if not r["ok"]]
        at += seconds
    out["hang_failure_p50_s"] = chaos.loadgen.percentile(hang_failures, 50)
    return out


def main():
    args = common.arguments("breaker", __doc__, url=False)
    setups = {"no breaker, no retries": OFF,
              **{f"cooldown {c} s": ("--breaker-cooldown", str(c)) for c in args.cfg["cooldowns"]}}
    runs, raw = [], []
    for repeat in range(args.cfg["repeats"]):
        # One setup after another within a repeat, so drift in the machine hits all of them.
        for setup, flags in setups.items():
            rows, received, retries = chaos.run_setup(flags, args.cfg["rate"],
                                                      args.cfg["seed"] + repeat)
            raw += [{"setup": setup, "repeat": repeat, **row} for row in rows]
            runs.append({"setup": setup, "repeat": repeat, "retries": retries,
                         **summarize(rows, received)})
            print(runs[-1], flush=True)
    common.save_raw(args, "breaker", raw)
    common.save(args, "breaker", {"runs": runs})


if __name__ == "__main__":
    main()
