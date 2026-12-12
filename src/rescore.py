"""Re-score finished episodes without re-running them.

Scoring is offline: the checkers read the saved DOM snapshots, the trajectory
and a result.json summary. So when the scoring side changes -- or when an
episode was run before we knew the checkers needed result.json -- we can fix
the record without spending the model budget again.

    python src/rescore.py pilot1            # rescore every episode of a run
    python src/rescore.py pilot1 --only demo
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from typing import Any, Dict, List

PROJECT = pathlib.Path(__file__).resolve().parent.parent
SRC = PROJECT / "src"
RESULTS = PROJECT / "results"
sys.path.insert(0, str(SRC))
from episode import score  # noqa: E402


def rebuild_result_json(ep_dir: pathlib.Path, rec: Dict[str, Any]) -> None:
    """Reconstruct what the agent would have written, from the trajectory."""
    traj_path = ep_dir / "traj.jsonl"
    history: List[Dict[str, Any]] = []
    query = rec.get("query", "")
    task = query
    done = False
    for line in traj_path.read_text(encoding="utf-8").splitlines() if traj_path.exists() else []:
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if row.get("state") == "initial":
            task = row.get("task", task)
            continue
        if row.get("action"):
            history.append(
                {
                    "step": int(row.get("step_num", len(history) + 1)) - 1,
                    "action": row["action"],
                    "result": row.get("result", {}),
                }
            )
        if row.get("state") == "done":
            done = True

    agent = rec.get("agent_result") or {}
    (ep_dir / "result.json").write_text(
        json.dumps(
            {
                "query": query,
                "task": task,
                "success": bool(agent.get("success", done)),
                "steps": agent.get("steps", len(history)),
                "execution_time": agent.get("execution_time", 0) or rec.get("wall_s", 0),
                "reason": agent.get("reason", "done" if done else "max_steps"),
                "message": "",
                "action_history": history,
                "model": rec.get("model", ""),
                "arm": rec.get("arm", ""),
            },
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    ap.add_argument("--only", default="", help="substring filter on episode name")
    ap.add_argument("--force", action="store_true", help="rebuild result.json even if present")
    args = ap.parse_args()

    run_dir = RESULTS / args.run
    eps = sorted((run_dir / "episodes").glob("*/episode.json"))
    changed: Dict[str, List[Dict[str, Any]]] = {"demo.jsonl": [], "main.jsonl": []}
    n_fixed = 0

    for path in eps:
        ep_dir = path.parent
        if args.only and args.only not in ep_dir.name:
            continue
        rec = json.loads(path.read_text(encoding="utf-8"))
        if args.force or not (ep_dir / "result.json").exists():
            rebuild_result_json(ep_dir, rec)
            n_fixed += 1
        before = rec.get("success")
        rec["eval"] = score(rec.get("project", "note"), int(rec.get("query_id", rec.get("qid", 0))), ep_dir)
        rec["success"] = bool(rec["eval"].get("overall_success"))
        rec["checkpoint_rate"] = rec["eval"].get("success_rate", 0.0)
        path.write_text(json.dumps(rec, ensure_ascii=False, indent=1), encoding="utf-8")
        tgt = "demo.jsonl" if ep_dir.name.startswith("demo_") else "main.jsonl"
        rec.setdefault("qid", rec.get("query_id"))
        changed[tgt].append(rec)
        flag = "" if before == rec["success"] else f"  ({before} -> {rec['success']})"
        err = rec["eval"].get("error")
        print(f"{ep_dir.name:34s} success={rec['success']!s:5s} cp={rec['checkpoint_rate']:.2f}"
              f"{flag}{'  EVAL ERROR: ' + str(err)[:60] if err else ''}")

    # Deliberately NOT rewriting demo.jsonl / main.jsonl here. Those rollups
    # carry two fields the per-episode record does not -- the ladder rung and
    # the skill-change overlap, which run_batch attaches when it drives a job
    # -- so regenerating them from episode.json silently drops the grouping
    # the analysis needs. (This bit us once: a rescore pass left 160 good
    # episodes with no level and no overlap.) rebuild_rollup.py reconstructs
    # them properly, so hand off to it.
    import subprocess

    print(f"\nrebuilt result.json for {n_fixed} episodes")
    print("rebuilding rollups via rebuild_rollup.py ...")
    subprocess.run(
        [sys.executable, str(pathlib.Path(__file__).resolve().parent / "rebuild_rollup.py"), args.run],
        check=False,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
