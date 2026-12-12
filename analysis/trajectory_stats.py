"""Trajectory-level statistics for the UI-TARS runs (final7b_note, final7b_ecom).

Per episode: checkpoints passed, steps, how often the agent repeats its last
action, the longest run of one identical action, how many actions failed, and
how far it got through the saved skill (skill steps matched in order).
"""
import ast, json, re, sys, glob, os, collections
import numpy as np

import pathlib
ROOT = pathlib.Path(__file__).resolve().parent.parent
D = str(ROOT / "results")
RUNS = ["final7b_note", "final7b_ecom"]
PAT = re.compile(r'(note|ecom)_q(\d+)_(L[0-3])_(C1|C2R1|C4)_s(\d+)$')


def parse(s):
    if isinstance(s, dict):
        return s
    try:
        return ast.literal_eval(s)
    except Exception:
        return {}


def key(a):
    p = a.get("parameters") or {}
    return (a.get("action_type"), p.get("selector"), (p.get("text") or "")[:60],
            p.get("x"), p.get("y"))


def skill_steps(r1):
    out = []
    for line in r1.splitlines():
        m = re.match(r'\s*\d+\.\s+(\w+)\s*(.*)', line)
        if not m:
            continue
        typ, rest = m.group(1), m.group(2)
        sel = re.search(r'selector=(.*?)(?:\s+text=|$)', rest)
        out.append((typ, sel.group(1).strip() if sel else None))
    return out


def in_order(actions, steps):
    """number of skill steps matched in order by (type, selector)"""
    j = 0
    for a in actions:
        if j >= len(steps):
            break
        t, sel = steps[j]
        if a[0] == t and (sel is None or a[1] == sel):
            j += 1
    return j


rows = []
for run in RUNS:
    skills = {}
    for f in glob.glob(f"{D}/{run}/skills/*.json"):
        s = json.load(open(f))
        skills[f"{s['project']}_q{s['query_id']}"] = skill_steps(s["R1"])
    for ep in sorted(glob.glob(f"{D}/{run}/episodes/*")):
        m = PAT.match(os.path.basename(ep))
        if not m or not os.path.exists(f"{ep}/episode.json"):
            continue
        rec = json.load(open(f"{ep}/episode.json"))
        if rec.get("error"):
            continue
        acts, ok, reasons = [], [], []
        if os.path.exists(f"{ep}/traj.jsonl"):
            for line in open(f"{ep}/traj.jsonl"):
                r = json.loads(line)
                if "action" not in r:
                    continue
                a = parse(r["action"])
                res = parse(r.get("result", {}))
                acts.append(key(a))
                ok.append(bool(res.get("success")))
                reasons.append(a.get("reasoning") or "")
        rep = sum(1 for i in range(1, len(acts)) if acts[i] == acts[i - 1])
        longest, cur, loop_start, best_start = 1 if acts else 0, 1, 0, 0
        for i in range(1, len(acts)):
            if acts[i] == acts[i - 1]:
                cur += 1
            else:
                cur, loop_start = 1, i
            if cur > longest:
                longest, best_start = cur, loop_start
        cps = (rec.get("eval") or {}).get("checkpoints") or {}
        wf = f"{m.group(1)}_q{m.group(2)}"
        steps = skills.get(wf, [])
        rows.append(dict(
            wf=wf, site=m.group(1), lv=m.group(3), arm=m.group(4), seed=int(m.group(5)),
            cp=float(rec.get("checkpoint_rate") or 0), success=bool(rec.get("success")),
            cps={k: bool(v) for k, v in cps.items()},
            n=len(acts), rep=rep, longest=longest, loop_start=best_start,
            fail=sum(1 for x in ok if not x), types=[a[0] for a in acts],
            done=any(a[0] in ("DONE", "FINISH", "STOP") for a in acts),
            skill_n=len(steps), skill_in_order=in_order(acts, steps) if steps else 0,
            first_actions=[a[:2] for a in acts[:4]],
            reasons_nonempty=sum(1 for x in reasons if x.strip()),
            reasons=reasons, acts=acts,
        ))

json.dump([{k: v for k, v in r.items() if k not in ("reasons", "acts")} for r in rows],
          open(str(ROOT / "analysis" / "out" / "traj_rows.json"), "w"), indent=0, default=str)
print("episodes", len(rows))

def agg(rs, f):
    v = [f(r) for r in rs]
    return np.mean(v) if v else float("nan")

by = collections.defaultdict(list)
for r in rows:
    by[r["arm"]].append(r)
print("\n== per arm (all workflows, all levels)")
for arm in ["C1", "C2R1", "C4"]:
    rs = by[arm]
    print(arm, "n=%d" % len(rs),
          "steps %.1f" % agg(rs, lambda r: r["n"]),
          "repeat-frac %.2f" % agg(rs, lambda r: r["rep"] / max(1, r["n"] - 1)),
          "longest-run %.1f" % agg(rs, lambda r: r["longest"]),
          "run>=10 %.2f" % agg(rs, lambda r: r["longest"] >= 10),
          "fail-frac %.2f" % agg(rs, lambda r: r["fail"] / max(1, r["n"])),
          "DONE %.2f" % agg(rs, lambda r: r["done"]),
          "hit30 %.2f" % agg(rs, lambda r: r["n"] >= 30),
          "reason-nonempty %.2f" % agg(rs, lambda r: r["reasons_nonempty"] / max(1, r["n"])))

print("\n== per workflow x arm x level: cp | skill steps matched in order / skill length | longest run")
for wf in sorted({r["wf"] for r in rows}):
    for arm in ["C1", "C2R1", "C4"]:
        line = []
        for lv in ["L0", "L1", "L2", "L3"]:
            rs = [r for r in rows if r["wf"] == wf and r["arm"] == arm and r["lv"] == lv]
            if not rs:
                line.append("   --   ")
                continue
            line.append("%.2f|%.1f/%d|%.0f" % (agg(rs, lambda r: r["cp"]), agg(rs, lambda r: r["skill_in_order"]),
                                              rs[0]["skill_n"], agg(rs, lambda r: r["longest"])))
        print(f"{wf:8s} {arm:5s}", "  ".join(line))

print("\n== which checkpoints pass (rate) per workflow x arm x level")
for wf in sorted({r["wf"] for r in rows}):
    names = sorted({k for r in rows if r["wf"] == wf for k in r["cps"]})
    for arm in ["C1", "C2R1", "C4"]:
        for lv in ["L0", "L1", "L2", "L3"]:
            rs = [r for r in rows if r["wf"] == wf and r["arm"] == arm and r["lv"] == lv]
            if not rs:
                continue
            print(f"{wf:8s} {arm:5s} {lv}", " ".join("%s=%.2f" % (n.split('_', 1)[0], agg(rs, lambda r: r['cps'].get(n, False))) for n in names))
    print("   names:", names)

# C4: does the model ever talk about checking / replacing a step?
kw = re.compile(r"not (present|visible|found|available)|instead|replace|moved|missing|more menu|\bMore\b|alternative|cannot find|can't find", re.I)
print("\n== repair language in reasoning (fraction of episodes with >=1 match)")
for arm in ["C1", "C2R1", "C4"]:
    for lv in ["L0", "L1", "L2", "L3"]:
        rs = [r for r in rows if r["arm"] == arm and r["lv"] == lv]
        if rs:
            print(arm, lv, "%.2f" % np.mean([any(kw.search(x) for x in r["reasons"]) for r in rs]), "n=%d" % len(rs))

# first actions under L3: what does the agent do when skill step 1's control is gone?
print("\n== sample of first 4 actions, L3 skill arms")
for wf in sorted({r["wf"] for r in rows}):
    rs = [r for r in rows if r["wf"] == wf and r["lv"] == "L3" and r["arm"] == "C2R1"][:2]
    for r in rs:
        print(wf, r["seed"], r["first_actions"], "fail=%d longest=%d" % (r["fail"], r["longest"]))
