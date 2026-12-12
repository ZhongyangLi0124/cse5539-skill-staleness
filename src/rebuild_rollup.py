"""Rebuild a run's demo.jsonl / main.jsonl from the episode directories.

The rollup files carry two fields the per-episode record does not: the ladder
rung and the skill-change overlap, which run_batch attaches when it drives a
job. Anything that regenerates the rollup from episode.json alone therefore
drops them, and the analysis silently loses its grouping.

Both are recoverable without re-running anything:

  level    from the episode directory name, <project>_q<id>_<level>_<arm>_s<n>
  overlap  recomputed from the change manifest stored in the episode record
           and the skill's anchors, which is how it was defined in the first
           place

    python src/rebuild_rollup.py pilot3
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import sys
from typing import Any, Dict, Optional

PROJECT = pathlib.Path(__file__).resolve().parent.parent
SRC = PROJECT / "src"
RESULTS = PROJECT / "results"
sys.path.insert(0, str(SRC))
from skills import overlap  # noqa: E402

NAME = re.compile(r"^(?P<project>[a-z]+)_q(?P<qid>\d+)_(?P<level>L\d)_(?P<arm>[A-Z0-9]+)_s(?P<seed>\d+)$")
DEMO = re.compile(r"^demo_(?P<project>[a-z]+)_q(?P<qid>\d+)_s(?P<seed>\d+)$")


def load_skill(run_dir: pathlib.Path, project: str, qid: int) -> Optional[Dict[str, Any]]:
    for name in (f"{project}_q{qid}.json", f"q{qid}.json"):
        p = run_dir / "skills" / name
        if p.exists():
            return json.loads(p.read_text(encoding="utf-8"))
    return None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("run")
    args = ap.parse_args()
    run_dir = RESULTS / args.run

    demo_rows, main_rows = [], []
    skills: Dict[str, Optional[Dict[str, Any]]] = {}
    missing_overlap = 0

    for path in sorted((run_dir / "episodes").glob("*/episode.json")):
        rec = json.loads(path.read_text(encoding="utf-8"))
        name = path.parent.name
        m = NAME.match(name)
        if m:
            project = m.group("project")
            qid = int(m.group("qid"))
            rec["project"] = project
            rec["qid"] = qid
            rec["query_id"] = qid
            rec["arm"] = m.group("arm")
            rec["seed"] = int(m.group("seed"))
            rec["level"] = m.group("level")

            key = f"{project}:{qid}"
            if key not in skills:
                skills[key] = load_skill(run_dir, project, qid)
            skill = skills[key]
            change = rec.get("change") or {}
            if skill and change:
                rec["overlap"] = overlap(skill, change)
            else:
                rec.setdefault("overlap", 0.0)
                missing_overlap += 1
            main_rows.append(rec)
            continue

        d = DEMO.match(name)
        if d:
            rec["project"] = d.group("project")
            rec["qid"] = int(d.group("qid"))
            rec["query_id"] = rec["qid"]
            rec["arm"] = "C1"
            rec["seed"] = int(d.group("seed"))
            rec["level"] = "L0"
            rec["overlap"] = 0.0
            demo_rows.append(rec)

    for fname, rows in (("demo.jsonl", demo_rows), ("main.jsonl", main_rows)):
        with (run_dir / fname).open("w", encoding="utf-8") as fh:
            for r in rows:
                fh.write(json.dumps(r, ensure_ascii=False) + "\n")
        print(f"{fname}: {len(rows)} records")

    if missing_overlap:
        print(f"!! {missing_overlap} ladder episodes had no skill or change manifest")

    by = {}
    for r in main_rows:
        by.setdefault((r["project"], r["qid"], r["level"]), set()).add(round(r["overlap"], 3))
    print("\noverlap by query and rung:")
    for k in sorted(by):
        print(f"  {k[0]} q{k[1]} {k[2]}: {sorted(by[k])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
