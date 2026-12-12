#!/usr/bin/env bash
# Overnight roller: run the Tier-1 batch across 1-hour debug-nextgen serve windows.
# Each window: bring up a UI-TARS-1.5-7B serve (instant on debug), tunnel to it,
# run ../run_study2.sh capped at 45 min (process-group killed, well before the serve's
# 1h limit), tear down. The batch is resumable, so windows converge; stop at RUN_DONE.
# note (q2,q7) runs first and is the must-have result; ecom (q1,q6,q8) follows.
set -u
SCR="$(cd "$(dirname "$0")" && pwd)"
PY="${PY:-$SCR/../../.venv/bin/python}"
RES="$SCR/../../results"
LOG="$SCR/roll_debug.log"
RUNOUT="$SCR/run_final7b_windows.log"
MAXWIN=30
CAP=2700                 # 45-min run cap; debug serve lives ~56 min from run start
JID=""; NODE=""
exec >>"$LOG" 2>&1
echo "########## ROLLER START $(date '+%F %T') ##########"

cleanup () {
  [ -n "$NODE" ] && pkill -f "8010:${NODE}:8000" 2>/dev/null
  [ -n "$JID" ]  && ssh osc "scancel $JID" 2>/dev/null
}
trap cleanup EXIT

serve_up () {   # echoes "<jid> <node> 8000" on success; nonzero exit on failure
  ssh osc bash -s <<'REMOTE'
jid=$(sbatch --partition=debug-nextgen --time=01:00:00 ~/serve_uitars.sbatch | grep -oE '[0-9]+' | head -1)
echo "SUBMITTED $jid" >&2
# wait up to ~40 min: hold fair-share queue position through busy bursts rather than
# churning (resubmit loses accrued priority). SLURM wall-time counts from job start, so
# a long queue wait does not eat the 1h run budget; 40 min covers queue+vLLM-load margin.
for i in $(seq 1 240); do
  line=$(squeue -j "$jid" -h -o '%T %N' 2>/dev/null)
  st=${line%% *}; nd=${line##* }
  echo "[$i] st=$st nd=$nd" >&2
  if [ "$st" = RUNNING ] && [ -n "$nd" ] && [ "$nd" != "$st" ]; then
    code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 5 "http://$nd:8000/v1/models" 2>/dev/null || echo 000)
    echo "   curl=$code" >&2
    [ "$code" = 200 ] && { echo "$jid $nd 8000"; exit 0; }
  fi
  [ -z "$st" ] && { echo "VANISHED" >&2; exit 3; }
  sleep 10
done
echo "SERVE_TIMEOUT $jid" >&2; scancel "$jid" 2>/dev/null; exit 2
REMOTE
}

count_done () {   # cleanly-finished episodes across both runs
  "$PY" - <<PY 2>/dev/null
import json, glob
tot = 0
for run in ("final7b_note", "final7b_ecom"):
    for p in glob.glob("$RES/%s/episodes/*/episode.json" % run):
        try:
            if not json.load(open(p)).get("error"):
                tot += 1
        except Exception:
            pass
print(tot)
PY
}

for w in $(seq 1 $MAXWIN); do
  echo "===== WINDOW $w  $(date '+%T') ====="
  R=$(serve_up); rc=$?
  if [ $rc -ne 0 ] || [ -z "$R" ]; then echo "serve_up failed (rc=$rc); back off 90s"; sleep 90; continue; fi
  set -- $R; JID=$1; NODE=$2; PORT=$3
  echo "serve up jid=$JID node=$NODE port=$PORT"

  pkill -f '8010:a[0-9].*:8000' 2>/dev/null; sleep 1
  ssh -N -f -o ServerAliveInterval=30 -o ServerAliveCountMax=3 -o ExitOnForwardFailure=yes \
      -L "8010:${NODE}:${PORT}" osc
  sleep 4
  code=$(curl -s -o /dev/null -w '%{http_code}' --max-time 8 http://127.0.0.1:8010/v1/models 2>/dev/null || echo 000)
  echo "tunnel curl=$code"
  if [ "$code" != 200 ]; then echo "tunnel failed"; ssh osc "scancel $JID" 2>/dev/null; JID=""; NODE=""; sleep 15; continue; fi

  export SW_BASE_URL=http://127.0.0.1:8010/v1 SW_API_KEY=dummy
  echo "--- window $w run (cap ${CAP}s) $(date '+%T') ---"
  outcome=$("$PY" "$SCR/run_window.py" "$CAP" "$RUNOUT")
  echo "window $w outcome: $outcome"

  pkill -f "8010:${NODE}:8000" 2>/dev/null
  ssh osc "scancel $JID" 2>/dev/null
  JID=""; NODE=""

  echo "cleanly-finished episodes so far: $(count_done) / 180"
  if echo "$outcome" | grep -q NATURAL && grep -q "RUN_DONE" "$RUNOUT"; then
    echo "######### ALL DONE at window $w #########"; break
  fi
done
echo "########## ROLLER END $(date '+%F %T') ##########"
