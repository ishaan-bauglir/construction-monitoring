#!/usr/bin/env bash
# Production launcher for 4x NVIDIA H200 Affinity Workers with NVIDIA MPS enabled.
set -euo pipefail

AFFINITY="${1:-linear_infra}"
GPU_ID="${2:-0}"

export CUDA_VISIBLE_DEVICES="${GPU_ID}"
export CM_AFFINITY="${AFFINITY}"
export CM_MAX_BATCH_SIZE="${CM_MAX_BATCH_SIZE:-20}"
export CM_BATCH_WINDOW_MS="${CM_BATCH_WINDOW_MS:-10}"
export CM_MAX_QUEUE_BACKPRESSURE="${CM_MAX_QUEUE_BACKPRESSURE:-1000}"

# Enable NVIDIA Multi-Process Service (MPS) so multiple pipeline kernels
# execute concurrently on separate SMs inside the 141 GB H200 GPU.
if command -v nvidia-cuda-mps-control >/dev/null 2>&1; then
    export CUDA_MPS_PIPE_DIRECTORY="/tmp/nvidia-mps-${GPU_ID}"
    export CUDA_MPS_LOG_DIRECTORY="/tmp/nvidia-mps-log-${GPU_ID}"
    mkdir -p "${CUDA_MPS_PIPE_DIRECTORY}" "${CUDA_MPS_LOG_DIRECTORY}"
    nvidia-cuda-mps-control -d || true
fi

echo "[H200-Worker] Launching affinity=${AFFINITY} on GPU=${GPU_ID} (batch=${CM_MAX_BATCH_SIZE}, window=${CM_BATCH_WINDOW_MS}ms)"
exec python -u -c "
import time
from scripts.enterprise.runtime import EnterpriseRuntime
rt = EnterpriseRuntime()
print('[H200-Worker] Resident and listening:', rt.metrics_snapshot(), flush=True)
while True:
    time.sleep(60)
"
