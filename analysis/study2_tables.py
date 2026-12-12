"""Paper numbers and figures from the copied UI-TARS episode records.

1. per workflow x level x arm checkpoint rate (raw checker)
2. the same with the checkpoints we found to be false positives removed
3. 'reached overlap': overlap computed only over the skill controls the agent
   actually clicked when following the skill on the clean page
4. figures: case panels, pooled scatter (overall vs reached overlap)
"""
import json, glob, os, re, collections
import numpy as np

import pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
D = str(ROOT / "results")
OUT = str(ROOT / "analysis" / "out")
os.makedirs(OUT, exist_ok=True)
PAT = re.compile(r'(note|ecom)_q(\d+)_(L[0-3])_(C1|C2R1|C4)_s(\d+)$')
LV = ["L0", "L1", "L2", "L3"]
# checkpoints that pass on the untouched start page (see paper, Sec. 6)
# checkpoints a do-nothing agent passes on the start page (null/ audit)
_null = json.load(open(f"{OUT}/null_agent.json"))
SPURIOUS = collections.defaultdict(set)
for _b, _cp in _null.items():
    _wf = "_".join(_b.split("_")[:2])
    SPURIOUS[_wf] |= {k for k, v in _cp.items() if v}
print("free checkpoints:", {k: sorted(v) for k, v in SPURIOUS.items()})

eps, ladders, anchors = [], {}, {}
for run in ["final7b_note", "final7b_ecom"]:
    lad = json.load(open(f"{D}/{run}/ladders.json"))
    site = "note" if "note" in run else "ecom"
    for q, rungs in lad.items():
        for r in rungs:
            ladders[(f"{site}_q{q}", r["level"])] = (r["overlap"], set(r["targets"]))
    for f in glob.glob(f"{D}/{run}/skills/*.json"):
        s = json.load(open(f))
        anchors[f"{s['project']}_q{s['query_id']}"] = s["anchors"]
    for ep in glob.glob(f"{D}/{run}/episodes/*"):
        m = PAT.match(os.path.basename(ep))
        if not m or not os.path.exists(f"{ep}/episode.json"):
            continue
        rec = json.load(open(f"{ep}/episode.json"))
        if rec.get("error") or rec.get("checkpoint_rate") is None:
            continue
        wf = f"{m.group(1)}_q{m.group(2)}"
        cps = (rec.get("eval") or {}).get("checkpoints") or {}
        clicks = []
        if os.path.exists(f"{ep}/probe.json"):
            try:
                clicks = json.load(open(f"{ep}/probe.json")).get("clicks", [])
            except Exception:
                pass
        real = [v for k, v in cps.items() if k not in SPURIOUS.get(wf, [])]
        eps.append(dict(wf=wf, lv=m.group(3), arm=m.group(4), seed=int(m.group(5)),
                        cp=float(rec["checkpoint_rate"]),
                        cp_real=(sum(map(bool, real)) / len(real)) if real else 0.0,
                        success=bool(rec.get("success")),
                        clicked={c.get("sig") for c in clicks if c.get("ctl") is not False and c.get("sig")}))
print("episodes", len(eps), collections.Counter(e["wf"] for e in eps))

WF = sorted({e["wf"] for e in eps}, key=lambda w: (w[:4] != "note", int(w.split("q")[1])))


def cell(wf, lv, arm, k="cp"):
    v = [e[k] for e in eps if e["wf"] == wf and e["lv"] == lv and e["arm"] == arm]
    return (np.mean(v), len(v)) if v else (np.nan, 0)


def perm_p(a, b, n=20000, rng=np.random.default_rng(0)):
    a, b = np.asarray(a, float), np.asarray(b, float)
    obs = a.mean() - b.mean()
    pool = np.concatenate([a, b])
    cnt = 0
    for _ in range(n):
        rng.shuffle(pool)
        if abs(pool[:len(a)].mean() - pool[len(a):].mean()) >= abs(obs) - 1e-12:
            cnt += 1
    return (cnt + 1) / (n + 1)


# reached set: skill anchors the agent clicked while following the skill on L0
reached = {}
for wf in WF:
    S = set(anchors.get(wf, []))
    hits = [e["clicked"] & S for e in eps if e["wf"] == wf and e["lv"] == "L0" and e["arm"] in ("C2R1", "C4")]
    cnt = collections.Counter(x for h in hits for x in h)
    reached[wf] = {x for x, c in cnt.items() if c >= len(hits) / 2}  # clicked in at least half of the runs
    print(wf, "anchors", anchors.get(wf), "\n    reached", sorted(reached[wf]))

table = []
for wf in WF:
    for lv in LV:
        o, T = ladders.get((wf, lv), (np.nan, set()))
        R = reached[wf]
        o_r = len(R & T) / len(R) if R else np.nan
        row = dict(wf=wf, lv=lv, o=o, o_r=o_r, moved_reached=sorted(R & T))
        for k in ("cp", "cp_real"):
            c1 = [e[k] for e in eps if e["wf"] == wf and e["lv"] == lv and e["arm"] == "C1"]
            for arm in ("C2R1", "C4"):
                a = [e[k] for e in eps if e["wf"] == wf and e["lv"] == lv and e["arm"] == arm]
                row[f"{arm}_{k}"] = np.mean(a) if a else np.nan
                row[f"gain_{arm}_{k}"] = (np.mean(a) - np.mean(c1)) if a and c1 else np.nan
            row[f"C1_{k}"] = np.mean(c1) if c1 else np.nan
            sk = [e[k] for e in eps if e["wf"] == wf and e["lv"] == lv and e["arm"] in ("C2R1", "C4")]
            row[f"p_{k}"] = perm_p(sk, c1) if sk and c1 and np.std(sk + c1) > 0 else 1.0
        row["n_c1"] = len([1 for e in eps if e["wf"] == wf and e["lv"] == lv and e["arm"] == "C1"])
        row["n_sk"] = len([1 for e in eps if e["wf"] == wf and e["lv"] == lv and e["arm"] != "C1"])
        table.append(row)

print("\nwf       lv   o     o_r   C1    C2R1  C4   gain(raw) p   | C1r  C2R1r gain(real) p  moved-reached")
for r in table:
    print(f"{r['wf']:8s} {r['lv']} {r['o']:.2f}  {r['o_r']:.2f}  {r['C1_cp']:.2f}  {r['C2R1_cp']:.2f}  {r['C4_cp']:.2f}  "
          f"{r['gain_C2R1_cp']:+.2f} {r['p_cp']:.3f} | {r['C1_cp_real']:.2f}  {r['C2R1_cp_real']:.2f}  {r['gain_C2R1_cp_real']:+.2f} {r['p_cp_real']:.3f}  {r['moved_reached']}")

# pooled slopes: overall overlap vs reached overlap, query-level points (both skill arms)
def slope_boot(xs, ys, groups, B=10000, rng=np.random.default_rng(1)):
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    b = np.polyfit(xs, ys, 1)[0]
    gs = sorted(set(groups)); idx = {g: [i for i, h in enumerate(groups) if h == g] for g in gs}
    bs = []
    for _ in range(B):
        pick = rng.choice(gs, len(gs))
        ii = [i for g in pick for i in idx[g]]
        if np.ptp(xs[ii]) == 0:
            continue
        bs.append(np.polyfit(xs[ii], ys[ii], 1)[0])
    bs = np.array(bs)
    p = 2 * min((bs <= 0).mean(), (bs >= 0).mean())
    return b, np.percentile(bs, [2.5, 97.5]), p

def slope_perm(xs, ys, n=20000, rng=np.random.default_rng(2)):
    xs, ys = np.asarray(xs, float), np.asarray(ys, float)
    b = np.polyfit(xs, ys, 1)[0]; c = 0
    for _ in range(n):
        if abs(np.polyfit(xs, rng.permutation(ys), 1)[0]) >= abs(b) - 1e-12: c += 1
    return b, (c + 1) / (n + 1)

for k in ("cp", "cp_real"):
    P = [(r["o"], r[f"gain_{a}_{k}"], r["wf"]) for r in table for a in ("C2R1", "C4")]
    b1, ci1, p1 = slope_boot([x[0] for x in P], [x[1] for x in P], [x[2] for x in P])
    b2, p2 = slope_perm([x[0] for x in P], [x[1] for x in P])
    print(f"[{k}] slope {b1:+.3f}  workflow-bootstrap CI[{ci1[0]:+.3f},{ci1[1]:+.3f}] p={p1:.3f} ; point-permutation p={p2:.3f}")
    helped_ = ["note_q2", "ecom_q1"]
    miss_ = [r[f"gain_{a}_{k}"] for r in table if r["wf"] in helped_ for a in ("C2R1", "C4") if r["o_r"] == 0]
    hit_ = [r[f"gain_{a}_{k}"] for r in table if r["wf"] in helped_ for a in ("C2R1", "C4") if r["o_r"] > 0]
    print(f"[{k}] helped wfs: gain when o_R=0 {np.mean(miss_):.3f} (n={len(miss_)}), o_R>0 {np.mean(hit_):.3f} (n={len(hit_)})")

pts = [(r["o"], r["o_r"], r[f"gain_{arm}_cp"], r["wf"], arm) for r in table for arm in ("C2R1", "C4")]
b, ci, p = slope_boot([x[0] for x in pts], [x[2] for x in pts], [x[3] for x in pts])
print(f"\npooled slope on overall overlap: {b:+.3f} CI[{ci[0]:+.3f},{ci[1]:+.3f}] p={p:.3f} n={len(pts)}")

# among workflows with a clean-page gain: gain when the change misses vs hits the reached controls
helped = [wf for wf in WF if np.nanmean([r["gain_C2R1_cp"] for r in table if r["wf"] == wf and r["lv"] == "L0"]) > 0.05]
print("workflows with clean-page gain:", helped)
miss = [r[f"gain_{a}_cp"] for r in table if r["wf"] in helped for a in ("C2R1", "C4") if r["o_r"] == 0]
hit = [r[f"gain_{a}_cp"] for r in table if r["wf"] in helped for a in ("C2R1", "C4") if r["o_r"] > 0]
print("gain when change misses reached controls: mean %.3f (n=%d) ; hits: mean %.3f (n=%d)" % (np.mean(miss), len(miss), np.mean(hit), len(hit)))
ovl_low = [r[f"gain_{a}_cp"] for r in table if r["wf"] in helped for a in ("C2R1", "C4") if r["o"] < 1]
ovl_hi = [r[f"gain_{a}_cp"] for r in table if r["wf"] in helped for a in ("C2R1", "C4") if r["o"] >= 1]
print("by overall overlap <1: %.3f (n=%d) ; =1: %.3f (n=%d)" % (np.mean(ovl_low), len(ovl_low), np.mean(ovl_hi), len(ovl_hi)))

# site-level per-level means (raw and real)
print("\nsite-level means")
for site in ("note", "ecom"):
    for lv in LV:
        line = []
        for k in ("cp", "cp_real"):
            m = {arm: np.mean([e[k] for e in eps if e["wf"].startswith(site) and e["lv"] == lv and e["arm"] == arm]) for arm in ("C1", "C2R1", "C4")}
            line.append("%s C1 %.2f C2R1 %.2f C4 %.2f" % (k, m["C1"], m["C2R1"], m["C4"]))
        print(site, lv, " | ".join(line))

# C4 vs C2R1 overall
a = [e["cp"] for e in eps if e["arm"] == "C4"]; b_ = [e["cp"] for e in eps if e["arm"] == "C2R1"]
print("\nC4 - C2R1 overall: %+.3f p=%.3f" % (np.mean(a) - np.mean(b_), perm_p(a, b_)))
print("full successes:", {arm: (sum(e['success'] for e in eps if e['arm'] == arm), sum(1 for e in eps if e['arm'] == arm)) for arm in ("C1", "C2R1", "C4")})

json.dump(dict(table=table, reached={k: sorted(v) for k, v in reached.items()}), open(f"{OUT}/analysis2.json", "w"), indent=1, default=float)

print("\nsite-level audited gain p (skill arms pooled vs C1)")
for site in ("note", "ecom"):
    for lv in LV:
        for k in ("cp", "cp_real"):
            sk = [e[k] for e in eps if e["wf"].startswith(site) and e["lv"] == lv and e["arm"] != "C1"]
            c1 = [e[k] for e in eps if e["wf"].startswith(site) and e["lv"] == lv and e["arm"] == "C1"]
            c2 = [e[k] for e in eps if e["wf"].startswith(site) and e["lv"] == lv and e["arm"] == "C2R1"]
            print(site, lv, k, "gain(C2R1) %+.2f" % (np.mean(c2) - np.mean(c1)), "p(skill arms vs C1) %.3f" % (perm_p(sk, c1) if np.std(sk + c1) > 0 else 1.0))
a = [e["cp_real"] for e in eps if e["arm"] == "C4"]; b_ = [e["cp_real"] for e in eps if e["arm"] == "C2R1"]
print("audited C4 - C2R1: %+.3f p=%.3f" % (np.mean(a) - np.mean(b_), perm_p(a, b_)))
print("audited C1 mean over all runs:", np.mean([e["cp_real"] for e in eps if e["arm"] == "C1"]), "max", max(e["cp_real"] for e in eps if e["arm"] == "C1"))

# ---- appendix table (report/tab_perwf.tex) ----
WL = {"note_q2": "Notes q2", "note_q7": "Notes q7", "ecom_q1": "Shop q1", "ecom_q6": "Shop q6", "ecom_q8": "Shop q8"}
L = [r"\begin{table*}[t]", r"\centering", r"\small", r"\setlength{\tabcolsep}{5pt}",
     r"\begin{tabular}{@{}ll|rr|rrr|rrr@{}}", r"\toprule",
     r" & & & & \multicolumn{3}{c|}{Raw} & \multicolumn{3}{c}{Audited} \\",
     r"Workflow & Rung & $o$ & $o_R$ & No skill & Skill & Repair & No skill & Skill & Repair \\", r"\midrule"]
prev = None
for r in table:
    if prev and prev != r["wf"]:
        L.append(r"\midrule")
    orr = "--" if r["o_r"] != r["o_r"] else "%.2f" % r["o_r"]
    L.append("%s & %s & %.2f & %s & %.2f & %.2f & %.2f & %.2f & %.2f & %.2f \\\\" % (
        WL[r["wf"]] if prev != r["wf"] else "", r["lv"], r["o"], orr, r["C1_cp"], r["C2R1_cp"], r["C4_cp"],
        r["C1_cp_real"], r["C2R1_cp_real"], r["C4_cp_real"]))
    prev = r["wf"]
L += [r"\bottomrule", r"\end{tabular}",
      r"\caption{Checkpoint rate per workflow and rung. $o_R$ is the reached overlap; it is undefined for notes q7, where the agent never followed the skill. Notes has six runs per cell, shop three.}",
      r"\label{tab:perwf}", r"\end{table*}"]
(ROOT / "report").mkdir(exist_ok=True)
open(ROOT / "report" / "tab_perwf.tex", "w").write("\n".join(L) + "\n")
