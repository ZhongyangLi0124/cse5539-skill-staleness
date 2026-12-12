import json, numpy as np, matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

import pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
S = str(ROOT / "analysis")
A = json.load(open(f"{S}/out/analysis2.json"))
T = A["table"]
plt.rcParams.update({"font.size": 8, "axes.labelsize": 8, "xtick.labelsize": 7, "ytick.labelsize": 7,
                     "legend.fontsize": 7, "axes.spines.top": False, "axes.spines.right": False,
                     "font.family": "DejaVu Sans", "pdf.fonttype": 42})
COL = {"C1": "#7f7f7f", "C2R1": "#1f77b4", "C4": "#d62728"}
LAB = {"C1": "No skill", "C2R1": "Saved skill", "C4": "Skill + repair"}
LV = ["L0", "L1", "L2", "L3"]


def get(wf, k):
    return {r["lv"]: r for r in T if r["wf"] == wf}


# ---- Figure: the two helped workflows, raw and audited -------------------
fig, axes = plt.subplots(1, 2, figsize=(3.3, 1.9), sharey=False)
for ax, (wf, title) in zip(axes, [("note_q2", "Notes q2"), ("ecom_q1", "Shop q1")]):
    rows = get(wf, "cp")
    for arm, ls, mk in [("C1", "-", "o"), ("C2R1", "-", "o"), ("C4", "--", "s")]:
        y = [rows[lv][f"{arm}_cp_real"] for lv in LV]
        ax.plot(range(4), y, ls, marker=mk, ms=4.5 if arm != "C4" else 2.5, lw=2.2 if arm != "C4" else 1.0,
                color=COL[arm], label=LAB[arm], zorder={"C1": 2, "C2R1": 3, "C4": 4}[arm])
    ax.set_xticks(range(4)); ax.set_xticklabels(LV)
    ax.set_ylim(-0.05, 1.12); ax.set_title(title, fontsize=8, pad=3)
    ax.grid(axis="y", color="#e5e5e5", lw=0.6)
axes[0].set_ylabel("Checkpoint rate (audited)")
from matplotlib.patches import Patch
h, l = axes[0].get_legend_handles_labels()
axes[0].legend(h, l, loc="upper left", frameon=False, handlelength=1.6, fontsize=6.3,
               borderaxespad=0.1, labelspacing=0.25, bbox_to_anchor=(0.0, 0.93))
fig.tight_layout(pad=0.3, w_pad=0.8)
fig.savefig(str(ROOT / "report" / "fig_case.pdf")); fig.savefig(f"{S}/out/fig_case.png", dpi=200)

# ---- Figure: one cell per workflow x rung --------------------------------
# Gain from the skill (audited), with overall overlap o and reached overlap o_R.
# Only the two workflows where the skill helped; the other three are zero at
# every rung (q6 L3 is the checker artifact). Repair gives the same numbers.
from matplotlib.patches import Rectangle
WF = [("note_q2", "Notes q2"), ("ecom_q1", "Shop q1")]
fig, ax = plt.subplots(figsize=(3.3, 1.6))
for r_i, (wf, name) in enumerate(WF):
    rows = get(wf, "cp")
    y0 = 1 - r_i
    for c_i, lv in enumerate(LV):
        g = rows[lv]["gain_C2R1_cp_real"]; o = rows[lv]["o"]; orr = rows[lv]["o_r"]
        kept = g > 0
        ax.add_patch(Rectangle((c_i + 0.04, y0 + 0.05), 0.92, 0.9,
                               facecolor="#cfe3f5" if kept else "#f3f3f3", edgecolor="none"))
        ax.text(c_i + 0.5, y0 + 0.66, f"+{g:.2f}" if kept else "0", ha="center", va="center",
                fontsize=9.5, fontweight="bold", color="#1f4e79" if kept else "#888")
        ax.text(c_i + 0.5, y0 + 0.37, f"$o$ = {o:.2f}".replace("0.00", "0"), ha="center", va="center",
                fontsize=7.6, color="#333")
        ax.text(c_i + 0.5, y0 + 0.16, f"$o_R$ = {orr:.2f}".replace("0.00", "0").replace("1.00", "1"),
                ha="center", va="center", fontsize=7.6, color="#333",
                fontweight="bold" if orr > 0 else "normal")
    ax.text(-0.08, y0 + 0.5, name, ha="right", va="center", fontsize=8.5)
for c_i, lv in enumerate(LV):
    ax.text(c_i + 0.5, 2.08, lv, ha="center", va="bottom", fontsize=8.5)
ax.set_xlim(-0.95, 4.0); ax.set_ylim(0, 2.3)
ax.axis("off")
fig.tight_layout(pad=0.1)
fig.savefig(str(ROOT / "report" / "fig_overlap.pdf")); fig.savefig(f"{S}/out/fig_overlap.png", dpi=200)
print("ok")
