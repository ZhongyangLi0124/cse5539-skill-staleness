#!/usr/bin/env bash
# Safety net for a hard deadline: at CUTOFF, stop collecting and build the
# report from whatever episodes exist. Runs regardless of whether the ladder
# finished, so there is always a compiled PDF with real numbers in it.
#
#   bash src/finalize_at.sh 22:55
set -u
ROOT="$HOME/Documents/Claude/cse5539_project"
PY="$ROOT/.venv/bin/python"
CUTOFF="${1:-22:55}"
cd "$ROOT"

echo "finalize scheduled for $CUTOFF (or earlier if the chain finishes first)"
while :; do
  now=$(date +%H:%M)
  [[ "$now" > "$CUTOFF" || "$now" == "$CUTOFF" ]] && { echo "cutoff reached at $now"; break; }
  if grep -q "ECOM CHAIN DONE" logs/chain_ecom.log 2>/dev/null; then
    echo "chain finished early at $now"; break
  fi
  sleep 20
done

# re-score anything whose record is incomplete, then rebuild everything
$PY src/rescore.py pilot3 > logs/finalize_rescore.log 2>&1 || true
$PY src/analyze.py pilot3 --field checkpoint_rate --json results/pilot3/report_cp.json \
  | tee results/pilot3/report_cp.txt
$PY src/analyze.py pilot3 --field success --json results/pilot3/report_sr.json \
  > results/pilot3/report_sr.txt 2>&1 || true
$PY src/make_tables.py pilot3 --out report --field checkpoint_rate
$PY src/plot_overlap.py pilot3 --out report/fig_overlap.pdf --field checkpoint_rate || true
export PATH="/Library/TeX/texbin:$PATH"
cd report
pdflatex -interaction=nonstopmode midterm.tex >/dev/null 2>&1
bibtex midterm >/dev/null 2>&1
pdflatex -interaction=nonstopmode midterm.tex >/dev/null 2>&1
pdflatex -interaction=nonstopmode midterm.tex 2>&1 | grep -E "Output written|^!" | head -3
echo "FINALIZE DONE"
