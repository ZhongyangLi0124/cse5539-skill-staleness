"""Turn one successful demonstration into a reusable skill, in three forms.

A demonstration is the result directory of an episode that the checker passed
on the clean site.  From its trajectory we build:

  R1 grounded  -- the literal action list, selectors and coordinates kept.
                  This is what agent-workflow-memory style systems store.
  R2 semantic  -- the same procedure stated as goals, with every locator
                  removed.
  R3 guarded   -- R2 plus, for each step, the condition that has to hold on
                  screen before the step makes sense.

and the skill's *anchors*: the signatures (tag + visible label) of the
controls the demonstration actually clicked, taken from the probe's click log.
Anchors are what a change can collide with, so they are what makes
overlap(skill, change) computable.

R2 and R3 are produced by one LLM call each, from R1 -- that is a rewrite of
text we already have, not a second chance to solve the task.
"""

from __future__ import annotations

import argparse
import json
import pathlib
import sys
from typing import Any, Dict, List, Optional

PROJECT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT / "stressweb"))

from test_api import call_openai  # noqa: E402

_SKIP = {"SCREENSHOT", "WAIT", "PARSE_ERROR"}


def load_trajectory(result_dir: pathlib.Path) -> List[Dict[str, Any]]:
    path = result_dir / "traj.jsonl"
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    return out


def load_clicks(result_dir: pathlib.Path) -> List[Dict[str, Any]]:
    path = result_dir / "probe.json"
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("clicks", [])
    except json.JSONDecodeError:
        return []


def anchors_from(result_dir: pathlib.Path) -> List[str]:
    seen: List[str] = []
    for c in load_clicks(result_dir):
        if c.get("ctl") is False:  # a click that hit no control anchors nothing
            continue
        sig = c.get("sig")
        if sig and sig not in seen:
            seen.append(sig)
    return seen


def grounded(traj: List[Dict[str, Any]]) -> str:
    """R1: the literal successful action list."""
    lines: List[str] = []
    n = 0
    for rec in traj:
        action = rec.get("action")
        if not action:
            continue
        kind = action.get("action_type", "")
        if kind in _SKIP:
            continue
        params = action.get("parameters", {}) or {}
        result = rec.get("result", {}) or {}
        # a step the environment rejected is not part of the procedure
        if "result" in rec and not result.get("success", True):
            continue
        n += 1
        bits = [f"{n}. {kind}"]
        if params.get("selector"):
            bits.append(f'selector={params["selector"]}')
        if params.get("x") is not None and params.get("y") is not None:
            bits.append(f'at ({int(params["x"])}, {int(params["y"])})')
        if params.get("text"):
            bits.append(f'text="{str(params["text"])[:120]}"')
        if params.get("url"):
            bits.append(f'url={params["url"]}')
        if params.get("key"):
            bits.append(f'key={params["key"]}')
        lines.append(" ".join(bits))
        if kind == "DONE":
            break
    return "\n".join(lines)


_R2_PROMPT = """Below is a recorded procedure that solved a web task, written as raw UI actions.

TASK: {task}

PROCEDURE:
{r1}

Rewrite it as a short numbered list of goal-level steps for someone who will do
the same task on the same site later. Rules:
- Say what each step accomplishes, e.g. "open a new blank document".
- Remove every CSS selector, every coordinate and every pixel position.
- You may name a control by the words printed on it only when that is the
  natural way to say the step.
- Keep any literal text that has to be typed exactly as it is.
- Same number of steps or fewer. Output only the numbered list."""

_R3_PROMPT = """Here is a procedure for a web task, stated as goals.

TASK: {task}

PROCEDURE:
{r2}

Rewrite it so that every step carries the condition that must hold on screen
before the step makes sense, in this shape:

N. [expect: <what must be visible>] <the step>

The expectation should be something a person could confirm from a screenshot,
and it should name the control or page the step depends on. Output only the
numbered list."""


def induce(
    result_dir: pathlib.Path,
    task: str,
    model: str = "gpt-4.1-mini",
    project: str = "",
    query_id: int = 0,
) -> Dict[str, Any]:
    traj = load_trajectory(result_dir)
    r1 = grounded(traj)
    if not r1.strip():
        raise ValueError(f"no usable actions in {result_dir}")

    r2 = call_openai(
        [{"role": "user", "content": _R2_PROMPT.format(task=task, r1=r1)}],
        model=model,
        max_tokens=1200,
    ).strip()
    r3 = call_openai(
        [{"role": "user", "content": _R3_PROMPT.format(task=task, r2=r2)}],
        model=model,
        max_tokens=1600,
    ).strip()

    return {
        "project": project,
        "query_id": query_id,
        "task": task,
        "source_episode": result_dir.name,
        "anchors": anchors_from(result_dir),
        "n_steps": len(r1.splitlines()),
        "R1": r1,
        "R2": r2,
        "R3": r3,
    }


def overlap(skill: Dict[str, Any], change: Dict[str, Any]) -> float:
    """Fraction of the skill's anchors that the change touches.

    `change` is a sw_change.json manifest. Targets may be full signatures
    ("button|bold") or bare label text ("bold"); anchors are always full
    signatures, so we compare on both.
    """
    anchors = skill.get("anchors") or []
    if not anchors:
        return 0.0
    targets = set(change.get("targets") or [])
    if not targets or change.get("mode") in (None, "none"):
        return 0.0
    hit = 0
    for a in anchors:
        text = a.split("|", 1)[1] if "|" in a else a
        if a in targets or text in targets:
            hit += 1
    return hit / len(anchors)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("result_dir")
    ap.add_argument("--task", required=True)
    ap.add_argument("--model", default="gpt-4.1-mini")
    ap.add_argument("--project", default="")
    ap.add_argument("--qid", type=int, default=0)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    skill = induce(
        pathlib.Path(args.result_dir).resolve(),
        args.task,
        model=args.model,
        project=args.project,
        query_id=args.qid,
    )
    out = pathlib.Path(args.out).resolve()
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(skill, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"{out}  anchors={len(skill['anchors'])}  steps={skill['n_steps']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
