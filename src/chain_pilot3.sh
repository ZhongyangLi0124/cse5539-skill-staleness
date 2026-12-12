#!/usr/bin/env bash
# Run the rest of pilot2 unattended: skills -> ladder -> analysis -> report.
# Waits for the demonstration phase to drain first.
set -u
ROOT="$HOME/Documents/Claude/cse5539_project"
PY="$ROOT/.venv/bin/python"
RUN=pilot3
cd "$ROOT"

echo "== waiting for the demonstration phase to finish =="
while [ "$(ps aux | grep -c '[r]un_batch.py demo')" -gt 0 ]; do sleep 20; done
while [ "$(ps aux | grep -c '[e]pisode.py')" -gt 0 ]; do sleep 20; done
echo "demonstrations done: $(grep -c '^\[' logs/phase1_pilot3.log 2>/dev/null) episodes"

echo
echo "== phase 2: catalogue + induce R1/R2/R3 =="
$PY src/run_batch.py skills --run $RUN --project note \
    --qids 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 --model gpt-4.1-mini 2>&1 | tee logs/phase2_pilot3.log

# keep the queries whose skill has enough anchors for the middle rung to mean
# something, most anchors first, at most six so the ladder fits the evening
QIDS=$($PY - <<'PY'
import json, pathlib
d = pathlib.Path("results/pilot3/skills")
rows = []
for p in sorted(d.glob("q*.json")):
    s = json.loads(p.read_text())
    n = len(s.get("anchors") or [])
    if n >= 3:
        rows.append((n, int(s["query_id"])))
rows.sort(reverse=True)
print(" ".join(str(q) for _, q in rows[:6]))
PY
)

if [ -z "$QIDS" ]; then
  echo
  echo "!! no query produced a skill with 3+ anchors; stopping before the ladder."
  echo "   (see logs/phase2_pilot3.log)"
  exit 2
fi
echo
echo "== phase 3: ladder x arms on queries: $QIDS =="
$PY src/run_batch.py main --run $RUN --project note --qids $QIDS \
    --arms C1 C2R1 C2R2 C4 --mode relocate --seeds 2 \
    --model gpt-4.1-mini --max-steps 30 --workers 4 2>&1 | tee logs/phase3_pilot3.log

echo
echo "== analysis =="
$PY src/analyze.py $RUN --field checkpoint_rate --json results/$RUN/report_cp.json \
  | tee results/$RUN/report_cp.txt
$PY src/analyze.py $RUN --field success --json results/$RUN/report_sr.json \
  | tee results/$RUN/report_sr.txt

echo
echo "== report =="
$PY src/make_tables.py $RUN --out report --field checkpoint_rate
$PY src/plot_overlap.py $RUN --out report/fig_overlap.pdf --field checkpoint_rate
export PATH="/Library/TeX/texbin:$PATH"
cd report
pdflatex -interaction=nonstopmode midterm.tex >/dev/null 2>&1
bibtex midterm >/dev/null 2>&1
pdflatex -interaction=nonstopmode midterm.tex >/dev/null 2>&1
pdflatex -interaction=nonstopmode midterm.tex 2>&1 | grep -E "Output written|^!" | head -3
cd ..

echo
echo "== spend =="
$PY - <<'PY'
import json, pathlib
tot = n = 0
for line in pathlib.Path("logs/api_usage.jsonl").read_text().splitlines():
    try: r = json.loads(line)
    except Exception: continue
    tot += r.get("usd", 0) or 0; n += 1
print(f"{n} calls, about ${tot:.2f}")
PY
echo "CHAIN DONE"
