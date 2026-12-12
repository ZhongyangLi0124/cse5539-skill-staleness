#!/usr/bin/env bash
# Second site: induce ecom skills once its demonstrations drain, then run the
# same ladder, so the analysis has more than two query clusters.
# Anchor threshold is 2 here, not 3: with two anchors the middle rung still
# means something (one of two touched), and we need the clusters.
set -u
ROOT="$HOME/Documents/Claude/cse5539_project"
PY="$ROOT/.venv/bin/python"
RUN=pilot3
cd "$ROOT"

echo "== waiting for the ecom demonstrations to finish =="
while [ "$(ps aux | grep -c '[r]un_batch.py demo')" -gt 0 ]; do sleep 20; done
while [ "$(ps aux | grep -c '[e]pisode.py')" -gt 0 ]; do sleep 20; done

echo
echo "== ecom skills =="
$PY src/run_batch.py skills --run $RUN --project ecom \
    --qids 1 2 3 4 5 6 7 8 9 10 11 12 --model gpt-4.1-mini 2>&1 | tee logs/phase2_ecom.log

QIDS=$($PY - <<'PY'
import json, pathlib
rows = []
for p in sorted(pathlib.Path("results/pilot3/skills").glob("ecom_q*.json")):
    s = json.loads(p.read_text())
    n = len(s.get("anchors") or [])
    if n >= 2:
        rows.append((n, int(s["query_id"])))
rows.sort(reverse=True)
print(" ".join(str(q) for _, q in rows[:6]))
PY
)
if [ -z "$QIDS" ]; then
  echo "!! no ecom skill with 2+ anchors; stopping."
  exit 2
fi

echo
echo "== ecom ladder on queries: $QIDS =="
$PY src/run_batch.py main --run $RUN --project ecom --qids $QIDS \
    --arms C1 C2R1 C2R2 C4 --mode relocate --seeds 2 \
    --model gpt-4.1-mini --max-steps 30 --workers 4 2>&1 | tee logs/phase3_ecom.log

echo
echo "== note q3 ladder (2 anchors, added now that the threshold is 2) =="
$PY src/run_batch.py main --run $RUN --project note --qids 3 \
    --arms C1 C2R1 C2R2 C4 --mode relocate --seeds 2 \
    --model gpt-4.1-mini --max-steps 30 --workers 4 2>&1 | tee logs/phase3_noteq3.log

echo
echo "== combined analysis =="
$PY src/analyze.py $RUN --field checkpoint_rate --json results/$RUN/report_cp.json \
  | tee results/$RUN/report_cp.txt
$PY src/analyze.py $RUN --field success --json results/$RUN/report_sr.json \
  | tee results/$RUN/report_sr.txt

$PY src/make_tables.py $RUN --out report --field checkpoint_rate
$PY src/plot_overlap.py $RUN --out report/fig_overlap.pdf --field checkpoint_rate
export PATH="/Library/TeX/texbin:$PATH"
cd report
pdflatex -interaction=nonstopmode midterm.tex >/dev/null 2>&1
bibtex midterm >/dev/null 2>&1
pdflatex -interaction=nonstopmode midterm.tex >/dev/null 2>&1
pdflatex -interaction=nonstopmode midterm.tex 2>&1 | grep -E "Output written|^!" | head -3
cd ..
echo "ECOM CHAIN DONE"
