#!/usr/bin/env bash
# Study 2: UI-TARS-1.5-7B on the change ladder (L0-L3) x {C1, C2R1, C4}.
# Needs an OpenAI-compatible endpoint for the model (see src/osc/), e.g.
#   export SW_BASE_URL=http://127.0.0.1:8010/v1 SW_API_KEY=dummy
# The skills are the Study 1 skills (results/<run>/skills/), copied into each run.
# Resumable: finished episodes are skipped, so it can be re-run after an interruption.
set -u
cd "$(dirname "$0")/.."
PY="${PY:-./.venv/bin/python}"
MODEL="ByteDance-Seed/UI-TARS-1.5-7B"
: "${SW_BASE_URL:?set SW_BASE_URL to the model endpoint}"
export SW_API_KEY="${SW_API_KEY:-dummy}"

code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "$SW_BASE_URL/models" || echo 000)
[ "$code" = "200" ] || { echo "endpoint $SW_BASE_URL not answering (HTTP $code)"; exit 3; }

run_ladder () {   # run project seeds qids...
  run="$1"; proj="$2"; seeds="$3"; shift 3
  $PY src/run_batch.py main --run "$run" --project "$proj" --qids "$@" \
      --arms C1 C2R1 C4 --mode relocate --seeds "$seeds" --change-seed 7 \
      --model "$MODEL" --max-steps 30 --workers 4
}
run_ladder final7b_note note 6 2 7
run_ladder final7b_ecom ecom 3 1 6 8
