"""Score a do-nothing agent: give each checker only the start page and an
empty trajectory, for every workflow and rung of Study 2.

Writes analysis/out/null_agent.json, which study2_tables.py uses to drop
checkpoints that pass without the agent doing anything.
"""
import json, pathlib, re, shutil, subprocess, sys, tempfile

ROOT = pathlib.Path(__file__).resolve().parent.parent
PAGES = ROOT / "results" / "start_pages"
EVAL = ROOT / "stressweb" / "evaluator"
OUT = ROOT / "analysis" / "out"
OUT.mkdir(parents=True, exist_ok=True)

res = {}
for page in sorted(PAGES.glob("*.html")):
    m = re.match(r"(note|ecom)_q(\d+)_(L\d)", page.stem)
    site, q, lv = m.groups()
    query = json.load(open(ROOT / "results" / f"final7b_{site}" / "episodes" / f"{page.stem}_C1_s0" / "episode.json"))["query"]
    with tempfile.TemporaryDirectory() as d:
        d = pathlib.Path(d)
        shutil.copy(page, d / "step_1_raw.html")
        (d / "traj.jsonl").write_text(json.dumps({"step_num": "0", "state": "initial", "task": query}) + "\n")
        (d / "result.json").write_text(json.dumps({"query": query, "task": query, "success": False, "steps": 0,
                                                    "reason": "", "message": "", "action_history": []}))
        p = subprocess.run([sys.executable, str(EVAL / f"{site}_query{q}.py"), str(d)], capture_output=True, text=True, timeout=120)
    s = p.stdout
    r = json.loads(s[s.find("{"): s.rfind("}") + 1])
    res[f"{page.stem}_C1_s0"] = r.get("checkpoints")
    print(page.stem, round(r.get("success_rate", 0), 2), [k for k, v in r["checkpoints"].items() if v])
json.dump(res, open(OUT / "null_agent.json", "w"), indent=1)
