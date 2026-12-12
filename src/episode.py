"""Run one StressWeb episode under one experimental arm, then score it.

Arms
----
C1    no skill
C2R1  skill, grounded representation (selectors / coordinates spelled out)
C2R2  skill, semantic representation (goal-level steps, no locators)
C2R3  skill, guarded representation (semantic + per-step preconditions)
C4    grounded skill + step-check-and-repair policy (ours)
C3    grounded skill + reflect-after-failure (Reflexion-style prompt)

Everything that differs between arms is the text wrapped around the query, so
the agent loop, environment and scorer stay byte-identical across arms.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import pathlib
import subprocess
import sys
import time
from typing import Any, Dict, List, Optional

PROJECT = pathlib.Path(__file__).resolve().parent.parent
STRESSWEB = PROJECT / "stressweb"
sys.path.insert(0, str(STRESSWEB))

from environment_manager import EnvironmentManager  # noqa: E402
from note_agent import NoteWebsiteAgent  # noqa: E402
from playwright_controller import PlaywrightController  # noqa: E402

ARMS = ["C1", "C2R1", "C2R2", "C2R3", "C3", "C4"]
REP_OF_ARM = {"C2R1": "R1", "C2R2": "R2", "C2R3": "R3", "C3": "R1", "C4": "R1"}

_SKILL_HEADER = (
    "\n\nYou have completed this task on this site before. "
    "Here is the procedure that worked:\n"
    "--- SAVED SKILL ---\n{skill}\n--- END SAVED SKILL ---\n"
)

_POLICY = {
    "C2R1": "Follow the saved skill.",
    "C2R2": "Follow the saved skill.",
    "C2R3": "Follow the saved skill.",
    "C3": (
        "Follow the saved skill. If an action fails, stop and say in one line why it "
        "failed and what you will do instead, then continue with the corrected plan."
    ),
    "C4": (
        "Before you perform each step of the saved skill, check in the current "
        "screenshot that the control that step names is actually present and looks "
        "the way the skill describes. If it is present, do the step. If it is NOT "
        "present, or it has moved, been renamed, or no longer responds, abandon that "
        "one step only: find another way to achieve that step's purpose from what is "
        "on screen now, and then resume the skill at the next step. If two steps in a "
        "row have to be replaced this way, stop using the saved skill entirely and "
        "solve the rest of the task from the screenshots."
    ),
}


def build_task(query: str, arm: str, skill: Optional[Dict[str, Any]]) -> str:
    if arm == "C1" or not skill:
        return query
    rep = REP_OF_ARM[arm]
    body = skill.get(rep) or skill.get("R1") or ""
    return query + _SKILL_HEADER.format(skill=body.strip()) + _POLICY[arm] + "\n"


async def _dump_page_state(controller: PlaywrightController) -> Dict[str, Any]:
    """Pull the probe's records out of the page before we tear the site down."""
    js = """
    (() => {
      const get = (k, d) => { try { return JSON.parse(sessionStorage.getItem(k)) ?? d; }
                              catch (e) { return d; } };
      return {
        clicks: get('__sw_clicks__', []),
        applied: get('__sw_applied__', []),
        catalog: get('__sw_catalog__', {})
      };
    })()
    """
    try:
        return await controller.page.evaluate(js)
    except Exception as exc:  # noqa: BLE001
        return {"clicks": [], "applied": [], "catalog": {}, "error": str(exc)}


def score(project: str, qid: int, result_dir: pathlib.Path) -> Dict[str, Any]:
    ev = STRESSWEB / "evaluator" / f"{project}_query{qid}.py"
    if not ev.exists():
        return {"overall_success": False, "error": f"no evaluator {ev.name}"}
    proc = subprocess.run(
        [sys.executable, str(ev), str(result_dir)],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(STRESSWEB),
    )
    def _parse(out: str):
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            # tolerate leading/trailing noise: grab the outermost {...}
            i, j = out.find("{"), out.rfind("}")
            if i != -1 and j > i:
                try:
                    return json.loads(out[i : j + 1])
                except json.JSONDecodeError:
                    return None
            return None

    res = _parse(proc.stdout or "")
    if res is not None:
        return res
    # transient failure (seen once as "no JSON" that re-scored fine): retry once
    proc = subprocess.run(
        [sys.executable, str(ev), str(result_dir)],
        capture_output=True,
        text=True,
        timeout=180,
        cwd=str(STRESSWEB),
    )
    res = _parse(proc.stdout or "")
    if res is not None:
        return res
    return {
        "overall_success": False,
        "error": "evaluator produced no JSON",
        "stdout": (proc.stdout or "")[-800:],
        "stderr": (proc.stderr or "")[-800:],
    }


def load_query(query_file: pathlib.Path, qid: int) -> str:
    """Queries are a numbered markdown list; entries may wrap over lines."""
    text = query_file.read_text(encoding="utf-8")
    items: Dict[int, List[str]] = {}
    cur: Optional[int] = None
    for line in text.splitlines():
        stripped = line.strip()
        head = stripped.split(".", 1)
        if len(head) == 2 and head[0].isdigit():
            cur = int(head[0])
            items[cur] = [head[1].strip()]
        elif cur is not None and stripped:
            items[cur].append(stripped)
    if qid not in items:
        raise KeyError(f"query {qid} not in {query_file}")
    return " ".join(items[qid]).strip()


async def run_episode(args: argparse.Namespace) -> Dict[str, Any]:
    out = pathlib.Path(args.out).resolve()
    out.mkdir(parents=True, exist_ok=True)

    query = load_query(pathlib.Path(args.query_file).resolve(), args.qid)
    skill = None
    if args.skill and pathlib.Path(args.skill).exists():
        skill = json.loads(pathlib.Path(args.skill).read_text(encoding="utf-8"))
    task = build_task(query, args.arm, skill)

    change = {}
    cj = pathlib.Path(args.site) / "sw_change.json"
    if cj.exists():
        change = json.loads(cj.read_text(encoding="utf-8"))

    os.environ["SW_RUN_TAG"] = out.name

    record: Dict[str, Any] = {
        "episode": out.name,
        "project": args.project,
        "query_id": args.qid,
        "arm": args.arm,
        "model": args.model,
        "seed": args.seed,
        "site": str(args.site),
        "change": change,
        "query": query,
        "max_steps": args.max_steps,
        "started": time.time(),
    }

    env = EnvironmentManager(args.site, reset_data=True, isolate_workspace=True)
    controller: Optional[PlaywrightController] = None
    t0 = time.time()
    try:
        url, fe_port, be_port = await env.start()
        record["url"] = url
        # upstream waits 10s for a selector and retries three times, so one
        # bad selector costs ~48s. The relocate change makes selectors fail on
        # purpose, so that path has to be cheap. Same settings for every arm,
        # so no arm is advantaged.
        controller = PlaywrightController(
            headless=True,
            slow_mo=120,
            selector_timeout_ms=args.selector_timeout_ms,
            action_max_retries=args.action_retries,
        )
        await controller.initialize()

        agent = NoteWebsiteAgent(
            controller=controller,
            model=args.model,
            max_steps=args.max_steps,
            result_dir=str(out),
            use_dom=True,
        )
        t_run = time.time()
        result = await agent.run_task(task, url)
        record["agent_result"] = {
            k: result.get(k) for k in ("success", "steps", "execution_time", "reason")
        }
        # The checkers read a result.json that note_agent never writes -- the
        # upstream batch driver that produced it is one of the modules missing
        # from the release. Without it every episode scores zero whatever the
        # agent did, so we write it here, with the query the checker expects
        # (not the skill-wrapped task the agent was given).
        (out / "result.json").write_text(
            json.dumps(
                {
                    "query": query,
                    "task": task,
                    "success": bool(result.get("success")),
                    "steps": result.get("steps", 0),
                    "execution_time": round(time.time() - t_run, 2),
                    "reason": result.get("reason", ""),
                    "message": result.get("message", ""),
                    "action_history": result.get("action_history", []),
                    "model": args.model,
                    "arm": args.arm,
                },
                ensure_ascii=False,
                indent=1,
            ),
            encoding="utf-8",
        )
        probe = await _dump_page_state(controller)
        (out / "probe.json").write_text(
            json.dumps(probe, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        record["n_clicks"] = len(probe.get("clicks", []))
        record["applied"] = probe.get("applied", [])
    except Exception as exc:  # noqa: BLE001
        record["error"] = f"{type(exc).__name__}: {exc}"[:500]
    finally:
        if controller is not None:
            try:
                await controller.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            await env.stop()
        except Exception:  # noqa: BLE001
            pass

    record["wall_s"] = round(time.time() - t0, 1)
    record["eval"] = score(args.project, args.qid, out)
    record["success"] = bool(record["eval"].get("overall_success"))
    record["checkpoint_rate"] = record["eval"].get("success_rate", 0.0)
    (out / "episode.json").write_text(
        json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    return record


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--site", required=True)
    ap.add_argument("--project", required=True)
    ap.add_argument("--query-file", required=True)
    ap.add_argument("--qid", type=int, required=True)
    ap.add_argument("--arm", default="C1", choices=ARMS)
    ap.add_argument("--skill", default="")
    ap.add_argument("--model", default="gpt-4.1-mini")
    ap.add_argument("--max-steps", type=int, default=25)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--selector-timeout-ms", type=int, default=5000)
    ap.add_argument("--action-retries", type=int, default=1)
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    rec = asyncio.run(run_episode(args))
    print(json.dumps({k: rec[k] for k in ("episode", "arm", "success", "checkpoint_rate", "wall_s")}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
