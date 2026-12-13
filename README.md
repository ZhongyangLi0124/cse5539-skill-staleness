# When do computer-use skills stop helping?

Code and data for our CSE 5539 (Autumn 2026) final project. The report is in
[`report/final.pdf`](report/final.pdf).

A web agent saves the steps of a task it solved once (a "skill") and follows
them again later. We change the website by moving chosen buttons into a
"More" menu, and ask when the saved skill stops helping. Each change is
measured by its overlap with the skill: the share of the skill's controls it
moves. Everything is built on top of the StressWeb benchmark (notes and shopsites).

## Contributors

- Zhongyang Li
- [Chenshun Ni (@nichenshun)](https://github.com/nichenshun)
- Ruilin Yan

## What is in here

```
src/                  our code
  probe_template.js     script injected into a site: applies a change, logs every click
  changes.py            builds a changed copy of a site from a JSON spec
  skills.py             turns a passing run into a skill; overlap(skill, change)
  episode.py            runs one episode in one condition and scores it
  run_batch.py          demo phase (find passing runs) and main phase (the ladder)
  analyze.py            Study 1 statistics (bootstrap over workflows)
  make_tables.py        Study 1 LaTeX tables
  test_probe.py         self-test for the injected script (no site needed)
  install_sites.sh      installs node_modules for the sites
  osc/                  serve UI-TARS-1.5-7B with vLLM on a Slurm GPU node + SSH tunnel
stressweb/            the StressWeb harness with our fixes (MIT, see LICENSE_UPSTREAM)
  evaluator/            upstream per-task checkers, unchanged
  queries/              upstream task lists
scripts/
  run_study2.sh         the Study 2 runs (UI-TARS-1.5-7B)
  osc/                  helper that runs Study 2 inside 1-hour GPU jobs
analysis/             everything behind the report's numbers and figures
  study2_stats.py       per-rung gains, pooled slope (raw scores)
  null_agent_audit.py   scores a do-nothing agent on every start page
  study2_tables.py      raw + audited scores, reached overlap, appendix table
  trajectory_stats.py   failed / repeated actions, loops, skill-following
  figures.py            the two figures in the report
  out/                  outputs of the scripts above
results/              episode records
  pilot3/               Study 1 (GPT-4.1-mini), 160 episodes + demos + skills
  final7b_note/         Study 2, notes site, 144 episodes
  final7b_ecom/         Study 2, shop site, 108 episodes
  start_pages/          start page of every task and rung (for the audit)
report/               LaTeX source of the final and midterm reports
docs/upstream_changes.patch   our edits to the StressWeb harness files
```

Each episode folder in `results/` has `episode.json` (condition, change,
checker output, checkpoint rate), `traj.jsonl` (every action and whether it
ran), `probe.json` (logged clicks) and `result.json`. Screenshots and full
HTML snapshots are left out to keep the repo small.

## Rebuild the report's numbers (no GPU, no sites needed)

Only `numpy` and `matplotlib` are needed.

```bash
python analysis/study2_stats.py        # Table 3 left half, pooled slope
python analysis/null_agent_audit.py    # Table 4 (do-nothing agent)
python analysis/study2_tables.py       # Table 3 right half, reached overlap, Table 6
python analysis/trajectory_stats.py    # Table 5
python analysis/figures.py             # Figures 1 and 2 -> report/
python src/analyze.py pilot3 --field checkpoint_rate   # Study 1 (Table 2)
```

Then build the report:

```bash
cd report && latexmk -pdf final.tex
```

## Running the experiments

### Setup

```bash
python3.12 -m venv .venv          # 3.12+: note_agent.py uses a nested f-string
./.venv/bin/pip install openai playwright pillow numpy psutil requests matplotlib
./.venv/bin/python -m playwright install chromium
```

The sites are not in this repo. Download the StressWeb data
(`StressWeb-data` on Hugging Face) and put the site folders under
`stressweb/websites/`, then install their node packages:

```bash
bash src/install_sites.sh     # uses node 20
```

Check the injected script without any site:

```bash
./.venv/bin/python src/test_probe.py
```

### Study 1 (GPT-4.1-mini)

Needs `OPENAI_API_KEY`.

```bash
bash src/run_pilot.sh pilot3
```

This runs the demo phase (no skill, clean site), turns the shortest passing
run of each task into a skill, builds the L0-L3 ladder for each task, and runs
all conditions on every rung.

### Study 2 (UI-TARS-1.5-7B)

Start a vLLM server for the model (`src/osc/serve_uitars.sbatch`, fill in your
own account and cache path), open a tunnel to it (`src/osc/tunnel.sh`), then:

```bash
export SW_BASE_URL=http://127.0.0.1:8010/v1 SW_API_KEY=dummy
bash scripts/run_study2.sh
```

The Study 2 runs reuse the Study 1 skill files (copy `results/pilot3/skills/`
into each run's `skills/` folder first). On a cluster with short GPU jobs,
`scripts/osc/roll_debug_windows.sh` starts a server, runs the batch for 45
minutes, stops, and repeats until every episode is done; it expects an SSH
host alias `osc` and the sbatch file in your home folder there.

## Things to know

- The harness fixes are listed in Section 4.1 of the report and in
  `docs/upstream_changes.patch`. The biggest one adds a short list of visible
  controls to the model's input; all conditions get it.
- Several StressWeb checkpoints pass on the untouched start page (see
  `analysis/null_agent_audit.py`). The report gives both raw and audited scores.
- Decoding is greedy, so repeated runs of one cell are nearly identical.
