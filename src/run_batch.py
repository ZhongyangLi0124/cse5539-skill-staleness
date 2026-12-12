"""Plan and run a batch of episodes, each in its own process.

Two phases.

  demo  -- run the no-skill arm on the clean site, several seeds per query.
           Queries the checker never passes are dropped (we cannot study how a
           skill decays for a task the model cannot do even once); the
           cheapest passing run becomes the demonstration for that query.

  main  -- for every surviving query, build a per-query change ladder and run
           every arm on every rung.

The ladder is the point of the design. For a query whose skill has anchor set
A, we build four sites:

  L0  clean                               overlap 0, no change at all
  L1  change applied to controls NOT in A overlap 0, same amount of change
  L2  change applied to half of A         overlap ~0.5
  L3  change applied to all of A          overlap 1

L1 is the control that the original proposal was missing: without it, a drop
at L3 could just mean "the page changed and that is confusing", rather than
"the skill's own steps went stale".
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import pathlib
import random
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

PROJECT = pathlib.Path(__file__).resolve().parent.parent
SRC = PROJECT / "src"
SITES = PROJECT / "stressweb" / "websites"
QUERIES = PROJECT / "stressweb" / "queries"
RESULTS = PROJECT / "results"
VENV_PY = PROJECT / ".venv" / "bin" / "python"

sys.path.insert(0, str(SRC))
from changes import build_variant  # noqa: E402
from skills import overlap  # noqa: E402

PROJECTS = {
    "note": "PRD_20260115_175319_note",
    "ecom": "PRD_20260126_155324_ecom",
    "food": "PRD_20260123_171546_food",
    "calendar": "PRD_20260128_221759_calendar",
    "file": "PRD_20260129_035820_file",
}


def base_site(project: str) -> pathlib.Path:
    # Non-iCloud override: SW_BASE_ROOT/<project>_site holds a freshly npm-installed
    # copy whose node_modules the iCloud sync has not evicted/corrupted.
    root = os.environ.get("SW_BASE_ROOT")
    if root:
        return pathlib.Path(root) / f"{project}_site"
    return SITES / PROJECTS[project] / "generated-website-query-1"


def query_file(project: str) -> pathlib.Path:
    return QUERIES / f"{project}_query.md"


def _run_one(job: Dict[str, Any]) -> Dict[str, Any]:
    cmd = [
        str(VENV_PY), str(SRC / "episode.py"),
        "--site", job["site"],
        "--project", job["project"],
        "--query-file", str(query_file(job["project"])),
        "--qid", str(job["qid"]),
        "--arm", job["arm"],
        "--model", job["model"],
        "--max-steps", str(job["max_steps"]),
        "--seed", str(job["seed"]),
        "--out", job["out"],
    ]
    if job.get("skill"):
        cmd += ["--skill", job["skill"]]
    t0 = time.time()
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=job.get("timeout", 1800))
        ok = proc.returncode == 0
        err = "" if ok else (proc.stderr or "")[-600:]
    except subprocess.TimeoutExpired:
        ok, err = False, "episode timeout"
    rec_path = pathlib.Path(job["out"]) / "episode.json"
    rec: Dict[str, Any] = {}
    if rec_path.exists():
        try:
            rec = json.loads(rec_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            pass
    rec.setdefault("episode", pathlib.Path(job["out"]).name)
    rec.update({k: job[k] for k in ("project", "qid", "arm", "seed", "model") if k in job})
    rec["level"] = job.get("level", "")
    rec["overlap"] = job.get("overlap", 0.0)
    rec["runner_ok"] = ok
    if err:
        rec["runner_err"] = err
    rec["runner_wall_s"] = round(time.time() - t0, 1)
    return rec


def _drive(jobs: List[Dict[str, Any]], out_jsonl: pathlib.Path, workers: int) -> List[Dict[str, Any]]:
    out_jsonl.parent.mkdir(parents=True, exist_ok=True)
    done: List[Dict[str, Any]] = []
    t0 = time.time()
    with out_jsonl.open("a", encoding="utf-8") as fh, cf.ThreadPoolExecutor(workers) as pool:
        futs = {pool.submit(_run_one, j): j for j in jobs}
        for i, fut in enumerate(cf.as_completed(futs), 1):
            rec = fut.result()
            done.append(rec)
            fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
            fh.flush()
            mark = "OK " if rec.get("success") else ("err" if rec.get("error") or not rec.get("runner_ok") else "-- ")
            print(
                f"[{i}/{len(jobs)}] {mark} {rec.get('episode')} "
                f"arm={rec.get('arm')} lvl={rec.get('level')} "
                f"cp={rec.get('checkpoint_rate', 0):.2f} {rec.get('runner_wall_s', 0)}s "
                f"| elapsed {int(time.time()-t0)}s",
                flush=True,
            )
    return done


# --------------------------------------------------------------------------


def cmd_demo(args: argparse.Namespace) -> int:
    run_dir = RESULTS / args.run
    # demonstrations must run with the probe in place, otherwise there is no
    # click log and the induced skills have no anchors. mode="none" injects
    # the recorder and changes nothing.
    site_dir = run_dir / "sites" / f"{args.project}_demo"
    build_variant(
        base_site(args.project), site_dir, mode="none", severity=0.0,
        targets=[], name=f"{args.project}_demo",
    )
    site = str(site_dir)
    jobs = []
    for qid in args.qids:
        for seed in range(args.seeds):
            name = f"demo_{args.project}_q{qid}_s{seed}"
            jobs.append(
                {
                    "site": site,
                    "project": args.project,
                    "qid": qid,
                    "arm": "C1",
                    "model": args.model,
                    "max_steps": args.max_steps,
                    "seed": seed,
                    "level": "L0",
                    "overlap": 0.0,
                    "out": str(run_dir / "episodes" / name),
                }
            )
    random.shuffle(jobs)
    _drive(jobs, run_dir / "demo.jsonl", args.workers)
    return 0


def cmd_skills(args: argparse.Namespace) -> int:
    """Between the two phases: merge the control catalogue and induce skills.

    One skill per query, from the cheapest demonstration the checker passed.
    A query nobody solved has no skill, so it drops out of the study -- we
    cannot ask how a skill decays for a task the model never did.
    """
    from skills import induce  # local import; needs the API key

    run_dir = RESULTS / args.run
    eps = run_dir / "episodes"

    # 1. catalogue of every control seen anywhere, for the L1 control rung
    catalog: Dict[str, int] = {}
    for probe in eps.glob("demo_*/probe.json"):
        try:
            cat = json.loads(probe.read_text(encoding="utf-8")).get("catalog", {})
        except json.JSONDecodeError:
            continue
        for sig, n in cat.items():
            catalog[sig] = catalog.get(sig, 0) + int(n)
    (run_dir / "catalog.json").write_text(
        json.dumps(catalog, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"catalog: {len(catalog)} distinct controls")

    # 2. group demo episodes by query, keep the passing ones
    # key on (project, query): note query 2 and ecom query 2 are different
    # tasks and must not share a skill file
    by_q: Dict[int, List[Dict[str, Any]]] = {}
    for line in (run_dir / "demo.jsonl").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        if rec.get("project") != args.project:
            continue
        if rec.get("success"):
            by_q.setdefault(int(rec.get("qid", rec.get("query_id", 0))), []).append(rec)

    skills_dir = run_dir / "skills"
    skills_dir.mkdir(parents=True, exist_ok=True)
    kept, dropped = [], []
    for qid in sorted(by_q):
        # cheapest = fewest steps, so the skill is the tightest procedure seen
        best = min(by_q[qid], key=lambda r: (r.get("agent_result") or {}).get("steps") or 999)
        rdir = eps / best["episode"]
        try:
            skill = induce(rdir, best.get("query", ""), model=args.model,
                           project=args.project, query_id=qid)
        except Exception as exc:  # noqa: BLE001
            print(f"  q{qid}: induction failed -- {exc}")
            dropped.append(qid)
            continue
        if not skill.get("anchors"):
            print(f"  q{qid}: demonstration clicked no control, dropping")
            dropped.append(qid)
            continue
        (skills_dir / f"{args.project}_q{qid}.json").write_text(
            json.dumps(skill, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        kept.append(qid)
        print(f"  q{qid}: {skill['n_steps']} steps, {len(skill['anchors'])} anchors "
              f"from {best['episode']}")
    print(f"\nkept {len(kept)} queries {kept}; dropped {dropped}")
    unsolved = sorted(set(args.qids or []) - set(by_q))
    if unsolved:
        print(f"never solved on the clean site: {unsolved}")
    return 0


def _pick_filler(catalog: Dict[str, int], anchors: List[str], k: int, seed: int) -> List[str]:
    """Controls the skill does not use, for the overlap-0 control condition."""
    pool = [s for s in catalog if s not in anchors]
    pool.sort()
    rng = random.Random(seed)
    rng.shuffle(pool)
    return pool[:k]


def build_ladder(
    project: str,
    qid: int,
    skill: Dict[str, Any],
    catalog: Dict[str, int],
    mode: str,
    out_root: pathlib.Path,
    seed: int = 1,
) -> List[Dict[str, Any]]:
    anchors: List[str] = list(skill.get("anchors") or [])
    rng = random.Random(1000 + qid)
    shuffled = anchors[:]
    rng.shuffle(shuffled)
    half = shuffled[: max(1, len(anchors) // 2)]

    specs = [
        ("L0", "none", []),
        ("L1", mode, _pick_filler(catalog, anchors, max(1, len(anchors)), seed)),
        ("L2", mode, half),
        ("L3", mode, anchors),
    ]
    out: List[Dict[str, Any]] = []
    for level, m, targets in specs:
        site_dir = out_root / f"{project}_q{qid}_{level}"
        relabel = {}
        if m == "relabel":
            relabel = {t: _reword(t) for t in targets}
        build_variant(
            base_site(project),
            site_dir,
            mode=m,
            severity=1.0,
            targets=targets,
            relabel=relabel,
            seed=seed,
            name=f"{project}_q{qid}_{level}",
        )
        change = json.loads((site_dir / "sw_change.json").read_text(encoding="utf-8"))
        out.append(
            {
                "level": level,
                "site": str(site_dir),
                "targets": targets,
                "overlap": overlap(skill, change),
            }
        )
    return out


_WORDS = {
    "new": "Fresh", "document": "File", "save": "Store", "create": "Make",
    "bold": "Strong", "delete": "Remove", "add": "Insert", "search": "Find",
    "settings": "Options", "templates": "Presets", "workspace": "Space",
    "folder": "Directory", "share": "Distribute", "cancel": "Dismiss",
}


def _reword(sig: str) -> str:
    text = sig.split("|", 1)[1] if "|" in sig else sig
    words = []
    for w in text.split():
        words.append(_WORDS.get(w.lower().strip(".,:"), w.capitalize()))
    return " ".join(words)[:40] or "Action"


def cmd_main(args: argparse.Namespace) -> int:
    run_dir = RESULTS / args.run
    skills_dir = run_dir / "skills"
    sites_dir = run_dir / "sites"
    sites_dir.mkdir(parents=True, exist_ok=True)

    catalog: Dict[str, int] = {}
    cat_path = run_dir / "catalog.json"
    if cat_path.exists():
        catalog = json.loads(cat_path.read_text(encoding="utf-8"))

    jobs: List[Dict[str, Any]] = []
    ladder_index: Dict[str, Any] = {}
    pattern = f"{args.project}_q*.json"
    found = sorted(skills_dir.glob(pattern)) or sorted(skills_dir.glob("q*.json"))
    for skill_path in found:
        skill = json.loads(skill_path.read_text(encoding="utf-8"))
        if skill.get("project") and skill["project"] != args.project:
            continue
        qid = int(skill["query_id"])
        if args.qids and qid not in args.qids:
            continue
        if not skill.get("anchors"):
            print(f"skip q{qid}: demonstration recorded no clicks")
            continue
        rungs = build_ladder(
            args.project, qid, skill, catalog, args.mode, sites_dir, seed=args.change_seed
        )
        ladder_index[str(qid)] = rungs
        for rung in rungs:
            for arm in args.arms:
                for seed in range(args.seeds):
                    name = f"{args.project}_q{qid}_{rung['level']}_{arm}_s{seed}"
                    out = run_dir / "episodes" / name
                    if (out / "episode.json").exists() and not args.force:
                        try:
                            _rec = json.loads((out / "episode.json").read_text())
                        except Exception:
                            _rec = {"error": "unreadable"}
                        # resume: keep cleanly-finished episodes; re-run ones that
                        # errored out (e.g. endpoint died when the GPU was preempted)
                        if not _rec.get("error"):
                            continue
                    jobs.append(
                        {
                            "site": rung["site"],
                            "project": args.project,
                            "qid": qid,
                            "arm": arm,
                            "model": args.model,
                            "max_steps": args.max_steps,
                            "seed": seed,
                            "level": rung["level"],
                            "overlap": rung["overlap"],
                            "skill": "" if arm == "C1" else str(skill_path),
                            "out": str(out),
                        }
                    )

    (run_dir / "ladders.json").write_text(
        json.dumps(ladder_index, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    print(f"planned {len(jobs)} episodes over {len(ladder_index)} queries")
    if args.dry_run:
        for j in jobs[:20]:
            print(" ", j["out"], j["overlap"])
        return 0
    random.shuffle(jobs)
    _drive(jobs, run_dir / "main.jsonl", args.workers)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    common = dict(model="gpt-4.1-mini", max_steps=25, workers=4)

    d = sub.add_parser("demo")
    d.add_argument("--run", required=True)
    d.add_argument("--project", default="note")
    d.add_argument("--qids", type=int, nargs="+", required=True)
    d.add_argument("--seeds", type=int, default=2)
    d.add_argument("--model", default=common["model"])
    d.add_argument("--max-steps", type=int, default=common["max_steps"])
    d.add_argument("--workers", type=int, default=common["workers"])
    d.set_defaults(func=cmd_demo)

    s = sub.add_parser("skills")
    s.add_argument("--run", required=True)
    s.add_argument("--project", default="note")
    s.add_argument("--qids", type=int, nargs="*", default=[])
    s.add_argument("--model", default=common["model"])
    s.set_defaults(func=cmd_skills)

    m = sub.add_parser("main")
    m.add_argument("--run", required=True)
    m.add_argument("--project", default="note")
    m.add_argument("--qids", type=int, nargs="*", default=[])
    m.add_argument("--arms", nargs="+", default=["C1", "C2R1", "C2R2", "C4"])
    m.add_argument("--mode", default="relocate")
    m.add_argument("--seeds", type=int, default=2)
    m.add_argument("--change-seed", type=int, default=7)
    m.add_argument("--model", default=common["model"])
    m.add_argument("--max-steps", type=int, default=common["max_steps"])
    m.add_argument("--workers", type=int, default=common["workers"])
    m.add_argument("--dry-run", action="store_true")
    m.add_argument("--force", action="store_true", help="re-run even if episode.json exists")
    m.set_defaults(func=cmd_main)

    args = ap.parse_args()
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
