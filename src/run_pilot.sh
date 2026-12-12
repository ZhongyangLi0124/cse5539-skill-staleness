#!/usr/bin/env bash
# One-shot pilot: demonstrations -> skills -> change ladder -> analysis.
#
#   bash src/run_pilot.sh [run_name]
#
# Phase 1 casts a wide net over queries because we cannot know in advance
# which ones the model can do at all; phase 3 only uses the ones that
# produced a skill with enough anchors for the ladder to have a middle rung.

set -euo pipefail
ROOT="$HOME/Documents/Claude/cse5539_project"
PY="$ROOT/.venv/bin/python"
RUN="${1:-pilot1}"
PROJECT="${PROJECT:-note}"
MODEL="${MODEL:-gpt-4.1-mini}"
WORKERS="${WORKERS:-4}"
MAX_STEPS="${MAX_STEPS:-25}"

# queries with enough structure that a skill has 3+ anchors
DEMO_QIDS="${DEMO_QIDS:-1 3 4 5 6 9 11 12 13 14}"

cd "$ROOT"
mkdir -p "results/$RUN"

echo "=============================================="
echo " phase 1  demonstrations (C1, clean site)"
echo "=============================================="
$PY src/run_batch.py demo --run "$RUN" --project "$PROJECT" \
    --qids $DEMO_QIDS --seeds 2 --model "$MODEL" \
    --max-steps "$MAX_STEPS" --workers "$WORKERS" \
  2>&1 | tee -a "results/$RUN/phase1.log"

echo
echo "=============================================="
echo " phase 2  induce skills (R1/R2/R3) + catalogue"
echo "=============================================="
$PY src/run_batch.py skills --run "$RUN" --project "$PROJECT" \
    --qids $DEMO_QIDS --model "$MODEL" \
  2>&1 | tee -a "results/$RUN/phase2.log"

echo
echo "=============================================="
echo " phase 3  change ladder x arms"
echo "=============================================="
$PY src/run_batch.py main --run "$RUN" --project "$PROJECT" \
    --arms C1 C2R1 C2R2 C4 --mode relocate --seeds 2 \
    --model "$MODEL" --max-steps "$MAX_STEPS" --workers "$WORKERS" \
  2>&1 | tee -a "results/$RUN/phase3.log"

echo
echo "=============================================="
echo " analysis"
echo "=============================================="
$PY src/analyze.py "$RUN" --json "results/$RUN/report.json" \
  | tee "results/$RUN/report.txt"

echo
echo "spend so far:"
$PY - <<PY
import json, pathlib
tot = 0.0; n = 0
p = pathlib.Path("logs/api_usage.jsonl")
for line in p.read_text().splitlines():
    try: r = json.loads(line)
    except Exception: continue
    tot += r.get("usd", 0) or 0; n += 1
print(f"  {n} calls, about \${tot:.2f}")
PY
