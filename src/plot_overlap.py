"""The report's one figure: skill benefit against skill--change overlap.

Each point is one (query, rung) cell: x is the fraction of that skill's
anchors the change touched, y is that cell's benefit, arm minus no-skill.
The line is the fit the analysis reports, and where it crosses zero is the
overlap past which a correct skill stops paying for itself.

    python src/plot_overlap.py pilot2 --out report/fig_overlap.pdf
"""

from __future__ import annotations

import argparse
import pathlib
import sys
from typing import Dict, List

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

SRC = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(SRC))
from analyze import LEVELS, load, mean, ols, qkey, usable  # noqa: E402

COLORS = {"C2R1": "#2a6fb0", "C2R2": "#c05a1f", "C2R3": "#5b8c3a", "C4": "#7a4b9c"}
NICE = {"C2R1": "grounded skill", "C2R2": "semantic skill",
        "C2R3": "guarded skill", "C4": "grounded + repair"}


def cells(rows: List[dict], arm: str, field: str) -> List[tuple]:
    out = []
    for lv in LEVELS:
        for k in sorted({qkey(r) for r in rows if qkey(r)}):
            a = [r for r in rows if r.get("level") == lv and r.get("arm") == arm and qkey(r) == k]
            b = [r for r in rows if r.get("level") == lv and r.get("arm") == "C1" and qkey(r) == k]
            if a and b:
                out.append((
                    mean([float(r.get("overlap") or 0.0) for r in a]),
                    mean([float(r.get(field) or 0) for r in a]) - mean([float(r.get(field) or 0) for r in b]),
                ))
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--out", default="report/fig_overlap.pdf")
    ap.add_argument("--field", default="checkpoint_rate")
    args = ap.parse_args()

    rows = usable([r for r in load(args.run) if r.get("_file") == "main.jsonl"])
    arms = [a for a in ("C2R1", "C2R2", "C2R3", "C4") if any(r.get("arm") == a for r in rows)]
    if not arms:
        print("no skill arms in this run yet; nothing to plot")
        return 1

    fig, ax = plt.subplots(figsize=(5.0, 3.3))
    ax.axhline(0, color="#999", lw=0.8, zorder=1)

    for arm in arms:
        pts = cells(rows, arm, args.field)
        if not pts:
            continue
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        jitter = [x + (i % 5 - 2) * 0.012 for i, x in enumerate(xs)]
        ax.scatter(jitter, ys, s=22, alpha=0.55, color=COLORS.get(arm, "#555"),
                   edgecolors="none", zorder=2)
        fit = ols(xs, ys)
        if fit["slope"] == fit["slope"]:  # not nan
            gx = [0.0, 1.0]
            gy = [fit["intercept"], fit["intercept"] + fit["slope"]]
            ax.plot(gx, gy, color=COLORS.get(arm, "#555"), lw=2, zorder=3,
                    label=f"{NICE.get(arm, arm)} (slope {fit['slope']:+.2f})")
            zc = fit.get("zero_crossing")
            if zc is not None and 0 <= zc <= 1 and arm == "C2R1":
                ax.plot([zc], [0], marker="v", ms=8, color=COLORS[arm], zorder=4)
                ax.annotate(f"$o^\\star$={zc:.2f}", (zc, 0), textcoords="offset points",
                            xytext=(4, 8), fontsize=8, color=COLORS[arm])

    ax.set_xlabel("skill–change overlap $o$")
    ax.set_ylabel("skill benefit $B$")
    ax.set_xlim(-0.06, 1.06)
    ax.set_title("A skill helps until the change reaches its own steps", fontsize=10)
    ax.legend(fontsize=8, frameon=False, loc="best")
    ax.spines[["top", "right"]].set_visible(False)
    fig.tight_layout()

    out = pathlib.Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out)
    print(f"wrote {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
