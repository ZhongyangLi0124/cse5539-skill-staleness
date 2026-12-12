#!/usr/bin/env python3
"""Enhanced analysis for CSE5539 Tier-1 (UI-TARS-7B): skill-benefit-vs-UI-overlap decay.
numpy-only stats (bootstrap CI + permutation p). Query-level pooling across sites for power.
Outputs: analysis/out/study2_stats/{summary.md, results.json, decay_note.png, decay_ecom.png, benefit_vs_overlap.png}
"""
import json, glob, os, re, pathlib
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

ROOT = pathlib.Path(__file__).resolve().parent.parent
RES = str(ROOT / "results")
OUT = str(ROOT / "analysis" / "out" / "study2_stats")
os.makedirs(OUT, exist_ok=True)
RUNS = {"note": "final7b_note", "ecom": "final7b_ecom"}
ARMS = ["C1", "C2R1", "C4"]
LEVELS = ["L0", "L1", "L2", "L3"]
SKILL_ARMS = ["C2R1", "C4"]
rng = np.random.default_rng(0)

def load(site, run):
    rows = []
    for p in glob.glob(f"{RES}/{run}/episodes/*/episode.json"):
        name = os.path.basename(os.path.dirname(p))
        m = re.match(r'(note|ecom)_q(\d+)_(L[0-3])_(C1|C2R1|C4)_s(\d+)', name)
        if not m:
            continue
        try: r = json.load(open(p))
        except Exception: continue
        if r.get("error") or r.get("checkpoint_rate") is None:
            continue
        rows.append(dict(site=site, qid=m.group(2), level=m.group(3), arm=m.group(4),
                         seed=int(m.group(5)), cp=float(r["checkpoint_rate"])))
    return rows

def overlap_map(run):
    lad = json.load(open(f"{RES}/{run}/ladders.json"))
    return {(q, e["level"]): e["overlap"] for q, lv in lad.items() for e in lv}

data, OV = [], {}
for site, run in RUNS.items():
    data += load(site, run)
    for (q, lv), o in overlap_map(run).items():
        OV[(site, q, lv)] = o

def cps(site=None, qid=None, level=None, arm=None):
    return np.array([d["cp"] for d in data
                     if (site is None or d["site"] == site)
                     and (qid is None or d["qid"] == qid)
                     and (level is None or d["level"] == level)
                     and (arm is None or d["arm"] == arm)])

def mean_or_nan(a): return float(np.mean(a)) if len(a) else float("nan")

def boot_ci(a, f=np.mean, n=5000):
    a = np.asarray(a)
    if len(a) == 0: return (float("nan"), float("nan"))
    bs = [f(rng.choice(a, len(a), replace=True)) for _ in range(n)]
    return (float(np.percentile(bs, 2.5)), float(np.percentile(bs, 97.5)))

def perm_p_diff(a, b, n=10000):
    """two-sided permutation test on mean(a)-mean(b)."""
    a, b = np.asarray(a), np.asarray(b)
    if len(a) == 0 or len(b) == 0: return float("nan")
    obs = abs(a.mean() - b.mean()); pool = np.concatenate([a, b]); na = len(a); c = 0
    for _ in range(n):
        rng.shuffle(pool)
        if abs(pool[:na].mean() - pool[na:].mean()) >= obs - 1e-12: c += 1
    return (c + 1) / (n + 1)

# ---------- per-site cells + per-level benefit ----------
report = {"sites": {}, "pooled": {}}
for site in RUNS:
    qids = sorted({d["qid"] for d in data if d["site"] == site})
    cells, benefit = {}, {}
    for lv in LEVELS:
        c1 = cps(site, None, lv, "C1")
        for arm in ARMS:
            a = cps(site, None, lv, arm)
            cells[f"{lv}/{arm}"] = dict(n=len(a), cp=mean_or_nan(a), ci=boot_ci(a))
        for arm in SKILL_ARMS:
            a = cps(site, None, lv, arm)
            d = mean_or_nan(a) - mean_or_nan(c1)
            benefit[f"{lv}/{arm}"] = dict(delta=d, p=perm_p_diff(a, c1),
                                          overlap=OV.get((site, qids[0], lv)))
    report["sites"][site] = dict(qids=qids, cells=cells, benefit=benefit)

# ---------- query-level benefit points (overlap, benefit) for regression ----------
pts = []  # (site, qid, level, arm, overlap, benefit)
for d_site in RUNS:
    for q in sorted({d["qid"] for d in data if d["site"] == d_site}):
        for lv in LEVELS:
            c1 = cps(d_site, q, lv, "C1")
            for arm in SKILL_ARMS:
                a = cps(d_site, q, lv, arm)
                if len(a) and len(c1):
                    pts.append((d_site, q, lv, arm,
                                OV.get((d_site, q, lv), np.nan),
                                a.mean() - c1.mean()))

def ols_slope(x, y):
    x, y = np.asarray(x, float), np.asarray(y, float)
    b1 = np.cov(x, y, bias=True)[0, 1] / np.var(x)
    return b1, y.mean() - b1 * x.mean()

def slope_with_ci(points, n=5000):
    x = np.array([p[4] for p in points]); y = np.array([p[5] for p in points])
    b1, b0 = ols_slope(x, y)
    bs = []
    idx = np.arange(len(points))
    for _ in range(n):
        s = rng.choice(idx, len(idx), replace=True)
        try: bs.append(ols_slope(x[s], y[s])[0])
        except Exception: pass
    lo, hi = np.percentile(bs, [2.5, 97.5])
    # permutation p: shuffle overlap vs benefit
    obs = abs(b1); c = 0; NP = 10000
    for _ in range(NP):
        ys = y.copy(); rng.shuffle(ys)
        if abs(ols_slope(x, ys)[0]) >= obs - 1e-12: c += 1
    return dict(slope=float(b1), intercept=float(b0), lo=float(lo), hi=float(hi),
                p=(c + 1) / (NP + 1), n=len(points),
                zero_crossing=(float(-b0 / b1) if b1 else float("inf")))

report["pooled"]["slope_all"] = slope_with_ci(pts)
for site in RUNS:
    report["pooled"][f"slope_{site}"] = slope_with_ci([p for p in pts if p[0] == site])

# ---------- primary paired contrast: benefit low-overlap (L0,L1) vs high (L3), by query ----------
def q_benefit(site, q, levels):
    vals = []
    for lv in levels:
        c1 = cps(site, q, lv, "C1")
        for arm in SKILL_ARMS:
            a = cps(site, q, lv, arm)
            if len(a) and len(c1): vals.append(a.mean() - c1.mean())
    return np.mean(vals) if vals else np.nan

low, high, qlabels = [], [], []
for site in RUNS:
    for q in sorted({d["qid"] for d in data if d["site"] == site}):
        lo_b = q_benefit(site, q, ["L0", "L1"]); hi_b = q_benefit(site, q, ["L3"])
        if not (np.isnan(lo_b) or np.isnan(hi_b)):
            low.append(lo_b); high.append(hi_b); qlabels.append(f"{site}_q{q}")
low, high = np.array(low), np.array(high); diff = low - high
# paired sign/permutation test (flip signs)
obs = diff.mean(); NP = 20000; c = 0
for _ in range(NP):
    signs = rng.choice([-1, 1], len(diff))
    if abs((signs * np.abs(diff)).mean()) >= abs(obs) - 1e-12: c += 1
report["pooled"]["lowVShigh_paired"] = dict(
    n_queries=len(diff), low_overlap_benefit=float(low.mean()),
    high_overlap_benefit=float(high.mean()), drop=float(diff.mean()),
    drop_ci=boot_ci(diff), p=(c + 1) / (NP + 1),
    per_query={lab: dict(low=float(l), high=float(h)) for lab, l, h in zip(qlabels, low, high)})

json.dump(report, open(f"{OUT}/results.json", "w"), indent=1)

# ---------- figures ----------
def decay_fig(site, path):
    qids = report["sites"][site]["qids"]
    ov = [OV[(site, qids[0], lv)] for lv in LEVELS]
    fig, ax = plt.subplots(figsize=(6, 4))
    colors = {"C1": "#888", "C2R1": "#1f77b4", "C4": "#d62728"}
    labels = {"C1": "C1 no-skill", "C2R1": "C2R1 grounded skill", "C4": "C4 skill+repair"}
    # C4 dashed squares so it reads clearly where it coincides with C2R1 (identical on note)
    styles = {"C1": dict(ls="-", marker="o", ms=6), "C2R1": dict(ls="-", marker="o", ms=7),
              "C4": dict(ls="--", marker="s", ms=5)}
    for arm in ARMS:
        y = [report["sites"][site]["cells"][f"{lv}/{arm}"]["cp"] for lv in LEVELS]
        lo = [report["sites"][site]["cells"][f"{lv}/{arm}"]["ci"][0] for lv in LEVELS]
        hi = [report["sites"][site]["cells"][f"{lv}/{arm}"]["ci"][1] for lv in LEVELS]
        ax.plot(range(4), y, color=colors[arm], label=labels[arm], **styles[arm])
        ax.fill_between(range(4), lo, hi, color=colors[arm], alpha=0.10)
    ax.set_xticks(range(4)); ax.set_xticklabels([f"{lv}\n(o={o:g})" for lv, o in zip(LEVELS, ov)])
    ax.set_ylabel("checkpoint rate"); ax.set_xlabel("UI change ladder (skill-change overlap)")
    ncell = report["sites"][site]["cells"]["L0/C1"]["n"]
    ax.set_title(f"{site}: skill benefit decays as UI overlap rises  (UI-TARS-7B, n={ncell}/cell)")
    ax.legend(fontsize=8); ax.grid(alpha=0.25); fig.tight_layout(); fig.savefig(path, dpi=140); plt.close(fig)

decay_fig("note", f"{OUT}/decay_note.png")
decay_fig("ecom", f"{OUT}/decay_ecom.png")

# benefit vs overlap scatter + pooled regression
fig, ax = plt.subplots(figsize=(6, 4.2))
mk = {"note": "o", "ecom": "s"}; cols = {"C2R1": "#1f77b4", "C4": "#d62728"}
for (site, q, lv, arm, o, b) in pts:
    ax.scatter(o + rng.uniform(-0.015, 0.015), b, marker=mk[site], color=cols[arm],
               alpha=0.6, s=28, edgecolors="none")
sl = report["pooled"]["slope_all"]
xx = np.linspace(0, 1, 50); ax.plot(xx, sl["intercept"] + sl["slope"] * xx, "k-", lw=2)
ax.axhline(0, color="#aaa", lw=0.8, ls="--")
ax.set_xlabel("skill–change overlap  o(s,c)"); ax.set_ylabel("skill benefit  (cp_skill − cp_noskill)")
ax.set_title(f"Benefit vs overlap (pooled): slope={sl['slope']:.3f} "
             f"[{sl['lo']:.3f},{sl['hi']:.3f}], p={sl['p']:.3f}, n={sl['n']}")
from matplotlib.lines import Line2D
leg = [Line2D([0],[0],marker='o',color='w',markerfacecolor='#1f77b4',label='C2R1'),
       Line2D([0],[0],marker='o',color='w',markerfacecolor='#d62728',label='C4'),
       Line2D([0],[0],marker='o',color='w',markerfacecolor='#555',label='note (o)'),
       Line2D([0],[0],marker='s',color='w',markerfacecolor='#555',label='ecom (sq)')]
ax.legend(handles=leg, fontsize=8); ax.grid(alpha=0.25); fig.tight_layout()
fig.savefig(f"{OUT}/benefit_vs_overlap.png", dpi=140); plt.close(fig)

# ---------- human summary ----------
L = []
tot = len(data)
L.append(f"# Tier-1 results (UI-TARS-1.5-7B) — skill-benefit decay vs UI overlap\n")
L.append(f"Episodes analyzed (clean): {tot}. Metric: checkpoint_rate (weak model ~never fully succeeds, so partial credit).\n")
for site in RUNS:
    s = report["sites"][site]
    L.append(f"\n## {site}  (queries {', '.join(s['qids'])})\n")
    L.append("| level (overlap) | C1 | C2R1 | C4 | skill benefit (C2R1−C1), p |")
    L.append("|---|---|---|---|---|")
    for lv in LEVELS:
        o = s["benefit"][f"{lv}/C2R1"]["overlap"]
        c1 = s["cells"][f"{lv}/C1"]["cp"]; c2 = s["cells"][f"{lv}/C2R1"]["cp"]; c4 = s["cells"][f"{lv}/C4"]["cp"]
        be = s["benefit"][f"{lv}/C2R1"]
        L.append(f"| {lv} (o={o:g}) | {c1:.2f} | {c2:.2f} | {c4:.2f} | {be['delta']:+.2f}, p={be['p']:.2f} |")
    sl = report["pooled"][f"slope_{site}"]
    L.append(f"\nbenefit~overlap slope (query-level) = {sl['slope']:+.3f}  CI[{sl['lo']:+.3f},{sl['hi']:+.3f}]  p={sl['p']:.3f}  (n={sl['n']})")
pa = report["pooled"]["lowVShigh_paired"]; sl = report["pooled"]["slope_all"]
L.append(f"\n## POOLED (note+ecom)\n")
L.append(f"benefit~overlap slope = {sl['slope']:+.3f}  CI[{sl['lo']:+.3f},{sl['hi']:+.3f}]  p={sl['p']:.3f}  n={sl['n']} points; zero-crossing o={sl['zero_crossing']:.2f}")
L.append(f"\nPrimary paired contrast (benefit low-overlap L0/L1 vs high-overlap L3, by query, n={pa['n_queries']} queries):")
L.append(f"  low-overlap benefit = {pa['low_overlap_benefit']:+.3f}, high-overlap = {pa['high_overlap_benefit']:+.3f}, DROP = {pa['drop']:+.3f} CI[{pa['drop_ci'][0]:+.3f},{pa['drop_ci'][1]:+.3f}], p={pa['p']:.3f}")
L.append("\nper-query low vs high:")
for lab, v in pa["per_query"].items():
    L.append(f"  {lab}: low={v['low']:+.2f}  high={v['high']:+.2f}  drop={v['low']-v['high']:+.2f}")
open(f"{OUT}/summary.md", "w").write("\n".join(L))
print("\n".join(L))
print(f"\n[figures + results.json + summary.md -> {OUT}]")
