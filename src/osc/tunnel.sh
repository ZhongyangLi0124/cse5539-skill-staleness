#!/usr/bin/env bash
# Forward the vLLM server running on an OSC compute node to localhost:8010.
# Reads the endpoint file the sbatch job writes to the OSC home directory.
set -euo pipefail

LOCAL_PORT="${LOCAL_PORT:-8010}"
REMOTE="${REMOTE:-osc}"

info="$(ssh -o BatchMode=yes "$REMOTE" 'cat ~/sw_vllm_endpoint.txt 2>/dev/null || true')"
if [ -z "$info" ]; then
  echo "No ~/sw_vllm_endpoint.txt on $REMOTE -- is the job running?"
  ssh -o BatchMode=yes "$REMOTE" 'squeue -u $USER -o "%.10i %.14P %.18j %.2t %.10M %R"'
  exit 1
fi
node="$(echo "$info"  | sed -n 's/^VLLM_NODE=//p')"
port="$(echo "$info"  | sed -n 's/^VLLM_PORT=//p')"
model="$(echo "$info" | sed -n 's/^VLLM_MODEL=//p')"
echo "node=$node port=$port model=$model"

echo "forwarding localhost:$LOCAL_PORT -> $node:$port (Ctrl-C to stop)"
echo "then:  export SW_BASE_URL=http://127.0.0.1:$LOCAL_PORT/v1 SW_API_KEY=dummy"
echo "       and pass --model $model"
exec ssh -N -L "${LOCAL_PORT}:${node}:${port}" "$REMOTE"
