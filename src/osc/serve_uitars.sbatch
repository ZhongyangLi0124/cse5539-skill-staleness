#!/bin/bash
# Serve UI-TARS-1.5-7B on one OSC GPU so the harness can use it through
# SW_BASE_URL.  Weights are already in the scratch HF cache, so the compute
# node needs no network.
#
#   sbatch --partition=<p> src/osc/serve_uitars.sbatch
#   # then on the Mac:  bash src/osc/tunnel.sh
#   # then:  export SW_BASE_URL=http://127.0.0.1:8010/v1 SW_API_KEY=dummy
#
#SBATCH --job-name=sw-uitars
#SBATCH --account=<YOUR_OSC_PROJECT>
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=1
#SBATCH --gpus-per-node=1
#SBATCH --cpus-per-task=12
#SBATCH --mem=80G
#SBATCH --time=04:00:00
#SBATCH --output=%x_%j.out
set -euo pipefail

MODEL="${MODEL:-ByteDance-Seed/UI-TARS-1.5-7B}"
PORT="${PORT:-8000}"

module load vllm/0.14.1
export HF_HOME=${HF_HOME:-/path/to/hf_cache}
export HF_HUB_OFFLINE=1

NODE="$(hostname -s)"
{ echo "VLLM_NODE=$NODE"; echo "VLLM_PORT=$PORT"; echo "VLLM_MODEL=$MODEL"; } \
  > "$HOME/sw_vllm_endpoint.txt"
echo "[serve] node=$NODE port=$PORT model=$MODEL"
nvidia-smi || true

# the agent sends up to three screenshots per step, so raise the image cap
exec vllm serve "$MODEL" \
  --host 0.0.0.0 --port "$PORT" \
  --served-model-name "$MODEL" \
  --max-model-len 32768 \
  --gpu-memory-utilization 0.92 \
  --limit-mm-per-prompt '{"image":5}'
