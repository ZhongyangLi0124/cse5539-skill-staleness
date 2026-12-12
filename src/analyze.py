"""Aggregate a run into the numbers the report needs.

Main quantities
---------------
SR(arm, level)        task success rate from the StressWeb checker
CP(arm, level)        checkpoint pass rate (partial credit)
B(level)              skill benefit = SR(C2R1) - SR(C1) at that rung
                      B < 0 means the stored skill actively hurts
repair gain           SR(C4)   - SR(C2R1)
representation gain   SR(C2R2) - SR(C2R1)

Confidence intervals are percentile bootstrap over episodes, clustered by
query so that one easy task cannot carry an arm. Differences between arms are
tested with a paired bootstrap over queries, which is the right unit here:
every arm sees the same queries at the same rungs.
"""

from __future__ import annotations

import argparse
import collections
import json
import math
import pathlib
import random
import sys
from typing import Any, Dict, Iterable, List, Optional, Tuple

PROJECT = pathlib.Path(__file__).resolve().parent.parent
RESULTS = PROJECT / "results"
LEVELS = ["L0", "L1", "L2", "L3"]


def load(run: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for name in ("main.jsonl", "demo.jsonl"):
        path = RESULTS / run / name
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            rec["_file"] = name
            out.append(rec)
    # a crashed episode is not a failed episode; drop it and count it separately
    return out


def usable(rows: Iterable[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [r for r in rows if r.get("eval") and "error" not in (r.get("eval") or {})]


def mean(xs: List[float]) -> float:
    return sum(xs) / len(xs) if xs else float("nan")


def qkey(r: Dict[str, Any]) -> Optional[str]:
    """Cluster key: a query is identified by its site as well as its number.

    note query 2 and ecom query 2 are different tasks; keying on the number
    alone would merge them into one cluster and understate the variance.
    """
    qid = r.get("qid", r.get("query_id"))
    if qid is None:
        return None
    return f"{r.get('project', '?')}:{int(qid)}"


def _by_query(rows: List[Dict[str, Any]], field: str) -> Dict[str, List[float]]:
    d: Dict[str, List[float]] = collections.defaultdict(list)
    for r in rows:
        k = qkey(r)
        if k is None:
            continue
        d[k].append(float(r.get(field, 0.0) or 0.0))
    return d


def cluster_bootstrap(
    rows: List[Dict[str, Any]], field: str = "success", n: int = 4000, seed: int = 0
) -> Tuple[float, float, float]:
    """Point estimate and 95% CI, resampling queries then episodes within them."""
    per_q = _by_query(rows, field)
    if not per_q:
        return float("nan"), float("nan"), float("nan")
    qids = list(per_q)
    point = mean([mean(per_q[q]) for q in qids])
    rng = random.Random(seed)
    draws = []
    for _ in range(n):
        picked = [rng.choice(qids) for _ in qids]
        vals = []
        for q in picked:
            xs = per_q[q]
            vals.append(mean([rng.choice(xs) for _ in xs]))
        draws.append(mean(vals))
    draws.sort()
    return point, draws[int(0.025 * n)], draws[int(0.975 * n)]


def paired_bootstrap(
    a: List[Dict[str, Any]], b: List[Dict[str, Any]], field: str = "success",
    n: int = 4000, seed: int = 0,
) -> Dict[str, float]:
    """Test SR(a) - SR(b), pairing on query id."""
    qa, qb = _by_query(a, field), _by_query(b, field)
    shared = sorted(set(qa) & set(qb))
    if not shared:
        return {"delta": float("nan"), "lo": float("nan"), "hi": float("nan"), "p": float("nan"), "n_q": 0}
    point = mean([mean(qa[q]) - mean(qb[q]) for q in shared])
    rng = random.Random(seed)
    draws = []
    for _ in range(n):
        picked = [rng.choice(shared) for _ in shared]
        draws.append(mean([mean(qa[q]) - mean(qb[q]) for q in picked]))
    draws.sort()
    lo, hi = draws[int(0.025 * n)], draws[int(0.975 * n)]
    # two-sided bootstrap p: how much of the distribution sits on the far side of 0
    share = sum(1 for d in draws if d <= 0) / n
    p = 2 * min(share, 1 - share)

    # With very few clusters the bootstrap is degenerate: resampling two
    # queries whose per-query deltas happen to agree gives an interval of
    # zero width and p = 0, which reads as overwhelming significance for
    # what is really no evidence at all. Refuse to report a p-value we
    # cannot support, rather than printing a number that flatters the result.
    degenerate = len(shared) < 4 or hi - lo < 1e-9
    if degenerate:
        p = float("nan")
    return {
        "delta": point,
        "lo": lo,
        "hi": hi,
        "p": p,
        "n_q": len(shared),
        "underpowered": bool(degenerate),
    }


def ols(xs: List[float], ys: List[float]) -> Dict[str, float]:
    """Least squares slope with a bootstrap CI; x is overlap, y is benefit."""
    n = len(xs)
    if n < 3:
        return {"slope": float("nan"), "intercept": float("nan"), "lo": float("nan"), "hi": float("nan"), "n": n}

    def fit(idx: List[int]) -> Tuple[float, float]:
        mx = mean([xs[i] for i in idx])
        my = mean([ys[i] for i in idx])
        num = sum((xs[i] - mx) * (ys[i] - my) for i in idx)
        den = sum((xs[i] - mx) ** 2 for i in idx)
        if den == 0:
            return float("nan"), my
        slope = num / den
        return slope, my - slope * mx

    slope, intercept = fit(list(range(n)))
    rng = random.Random(0)
    draws = []
    for _ in range(3000):
        idx = [rng.randrange(n) for _ in range(n)]
        s, _b = fit(idx)
        if not math.isnan(s):
            draws.append(s)
    draws.sort()
    lo = draws[int(0.025 * len(draws))] if draws else float("nan")
    hi = draws[int(0.975 * len(draws))] if draws else float("nan")
    zero = float("nan")
    if slope and not math.isnan(slope) and slope != 0:
        zero = -intercept / slope
    return {"slope": slope, "intercept": intercept, "lo": lo, "hi": hi, "n": n, "zero_crossing": zero}


def report(run: str, field: str = "success") -> Dict[str, Any]:
    rows_all = load(run)
    rows = usable([r for r in rows_all if r.get("_file") == "main.jsonl"])
    dropped = len([r for r in rows_all if r.get("_file") == "main.jsonl"]) - len(rows)

    n_clusters = len({qkey(r) for r in rows if qkey(r)})
    arms = sorted({r.get("arm", "") for r in rows if r.get("arm")})
    levels = [lv for lv in LEVELS if any(r.get("level") == lv for r in rows)]

    cells: Dict[str, Dict[str, Any]] = {}
    for lv in levels:
        for arm in arms:
            sel = [r for r in rows if r.get("level") == lv and r.get("arm") == arm]
            if not sel:
                continue
            pt, lo, hi = cluster_bootstrap(sel, field)
            cells[f"{lv}/{arm}"] = {
                "n": len(sel),
                "n_queries": len({qkey(r) for r in sel}),
                "sr": pt,
                "lo": lo,
                "hi": hi,
                "cp": mean([float(r.get("checkpoint_rate") or 0.0) for r in sel]),
                "overlap": mean([float(r.get("overlap") or 0.0) for r in sel]),
                "steps": mean([float((r.get("agent_result") or {}).get("steps") or 0) for r in sel]),
            }

    benefit: Dict[str, Any] = {}
    for lv in levels:
        a = [r for r in rows if r.get("level") == lv and r.get("arm") == "C2R1"]
        b = [r for r in rows if r.get("level") == lv and r.get("arm") == "C1"]
        if a and b:
            benefit[lv] = paired_bootstrap(a, b, field)
            benefit[lv]["overlap"] = mean([float(r.get("overlap") or 0.0) for r in a])

    # benefit as a function of overlap, one point per (query, rung)
    xs: List[float] = []
    ys: List[float] = []
    for lv in levels:
        for k in sorted({qkey(r) for r in rows if qkey(r)}):
            a = [r for r in rows if r.get("level") == lv and r.get("arm") == "C2R1" and qkey(r) == k]
            b = [r for r in rows if r.get("level") == lv and r.get("arm") == "C1" and qkey(r) == k]
            if a and b:
                xs.append(mean([float(r.get("overlap") or 0.0) for r in a]))
                ys.append(mean([float(r.get(field) or 0) for r in a]) - mean([float(r.get(field) or 0) for r in b]))

    contrasts: Dict[str, Any] = {}
    for name, hi_arm, lo_arm in [
        ("repair_gain_C4_vs_C2R1", "C4", "C2R1"),
        ("representation_gain_C2R2_vs_C2R1", "C2R2", "C2R1"),
        ("guarded_gain_C2R3_vs_C2R1", "C2R3", "C2R1"),
        ("reflexion_gain_C3_vs_C2R1", "C3", "C2R1"),
    ]:
        for scope, lvset in [("all", levels), ("stale", [lv for lv in levels if lv in ("L2", "L3")])]:
            a = [r for r in rows if r.get("arm") == hi_arm and r.get("level") in lvset]
            b = [r for r in rows if r.get("arm") == lo_arm and r.get("level") in lvset]
            if a and b:
                contrasts[f"{name}@{scope}"] = paired_bootstrap(a, b, field)

    return {
        "run": run,
        "field": field,
        "n_clusters": n_clusters,
        "underpowered": n_clusters < 4,
        "n_episodes": len(rows),
        "n_dropped": dropped,
        "arms": arms,
        "levels": levels,
        "cells": cells,
        "benefit_by_level": benefit,
        "benefit_vs_overlap": ols(xs, ys),
        "contrasts": contrasts,
    }


def fmt(rep: Dict[str, Any]) -> str:
    out: List[str] = []
    out.append(f"run={rep['run']}  metric={rep['field']}  episodes={rep['n_episodes']} (dropped {rep['n_dropped']})")
    if rep.get("underpowered"):
        out.append(f"!! only {rep['n_clusters']} distinct queries -- intervals and p-values are not interpretable")
    out.append("")
    head = f"{'level':6s} {'overlap':>8s} " + " ".join(f"{a:>16s}" for a in rep["arms"])
    out.append(head)
    out.append("-" * len(head))
    for lv in rep["levels"]:
        ov = next((c["overlap"] for k, c in rep["cells"].items() if k.startswith(lv + "/")), float("nan"))
        row = f"{lv:6s} {ov:8.2f} "
        for arm in rep["arms"]:
            c = rep["cells"].get(f"{lv}/{arm}")
            row += f"{(c['sr'] if c else float('nan')):>7.3f} (n={c['n'] if c else 0:>3d}) " if c else f"{'-':>16s} "
        out.append(row)
    out.append("")
    out.append("skill benefit  B = SR(C2R1) - SR(C1)")
    for lv, b in rep["benefit_by_level"].items():
        pstr = "n/a (too few queries)" if b.get("underpowered") else f"p={b['p']:.3f}"
        out.append(
            f"  {lv}  overlap={b.get('overlap', float('nan')):.2f}  "
            f"B={b['delta']:+.3f}  95% CI [{b['lo']:+.3f}, {b['hi']:+.3f}]  {pstr}  queries={b['n_q']}"
        )
    r = rep["benefit_vs_overlap"]
    out.append("")
    out.append(
        f"B on overlap: slope={r['slope']:+.3f} 95% CI [{r['lo']:+.3f}, {r['hi']:+.3f}] "
        f"(n={r['n']} query-rungs), benefit crosses zero at overlap={r.get('zero_crossing', float('nan')):.2f}"
    )
    out.append("")
    out.append("contrasts")
    for k, v in rep["contrasts"].items():
        pstr = "p=n/a" if v.get("underpowered") else f"p={v['p']:.3f}"
        out.append(f"  {k:46s} {v['delta']:+.3f} [{v['lo']:+.3f}, {v['hi']:+.3f}] {pstr} q={v['n_q']}")
    return "\n".join(out)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--field", default="success", choices=["success", "checkpoint_rate"])
    ap.add_argument("--json", default="")
    args = ap.parse_args()
    rep = report(args.run, args.field)
    print(fmt(rep))
    if args.json:
        pathlib.Path(args.json).write_text(json.dumps(rep, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
