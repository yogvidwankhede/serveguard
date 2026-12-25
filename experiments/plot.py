"""Draw curves results: plot.py [curves.json] [out.svg]."""
import json
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

source = sys.argv[1] if len(sys.argv) > 1 else "results/curves.json"
target = sys.argv[2] if len(sys.argv) > 2 else "docs/curves.svg"
with open(source) as f:
    data = json.load(f)
fig, axes = plt.subplots(1, 3, figsize=(13, 3.8))
panels = [("goodput_per_s", "Goodput (req/s meeting SLO)", None),
          ("ttft_p95_s", "p95 time to first token, admitted (s)", "log"),
          ("e2e_p95_s", "p95 end-to-end, admitted (s)", "log")]
setups = list(dict.fromkeys(r["setup"] for r in data["medians"]))
styles = zip(setups, ["o", "s", "^", "d", "v", "x"], ["-", "--", ":", "-.", "-", "--"], strict=False)
styles = {name: (marker, line) for name, marker, line in styles}
for ax, (key, title, scale) in zip(axes, panels, strict=True):
    for setup, (marker, line) in styles.items():
        rows = [r for r in data["medians"] if r["setup"] == setup and r[key] is not None]
        ax.plot([r["rate"] for r in rows], [r[key] for r in rows], marker=marker,
                linestyle=line, label=setup)
    ax.set_title(title, fontsize=10)
    ax.set_xlabel("offered load (req/s)")
    ax.grid(alpha=0.3)
    if scale:
        ax.set_yscale(scale)
axes[1].axhline(1.0, color="grey", linewidth=0.8)
axes[2].axhline(3.0, color="grey", linewidth=0.8)
axes[0].legend(fontsize=8)
fig.tight_layout()
fig.savefig(target, metadata={"Date": None})
