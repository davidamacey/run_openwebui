#!/bin/bash
# Run the full Glimmer / Inkling test matrix one stage at a time, at idle priority, yielding to other work.
#
#   scripts/run_model_matrix.sh            # whole matrix
#   scripts/run_model_matrix.sh glimmer-fp8 llama-inkling   # only the named stages
#
# Before every stage: stop if .claude/tmp/STOP exists or the relay inbox has unread mail (another
# project may be announcing a GPU window), then wait until the GPUs the stage needs are empty.
# Every stage tears its container down and checks the GPUs again. A failed stage is logged and the
# matrix goes on. Results land in docs/test_results/, one JSON + log + container log per stage.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

stop_file=".claude/tmp/STOP"
dequant_log=".claude/tmp/fp8_dequant.log"
max_wait="${MATRIX_GPU_WAIT:-10800}"

log() { echo "$(date +%T) $*"; }

gpus_busy() {
  local idx uuid
  for idx in ${1//,/ }; do
    uuid="$(nvidia-smi -i "$idx" --query-gpu=uuid --format=csv,noheader)"
    nvidia-smi --query-compute-apps=gpu_uuid --format=csv,noheader | grep -q "$uuid" && return 0
  done
  return 1
}

# name | layer | service | port | served model | gpus | env assignments (space separated)
STAGES=(
  "glimmer-bf16-tp2-drafter|glimmer|vllm-glimmer|8013|muse-glimmer|0,2|"
  "glimmer-bf16-tp2-tput|glimmer+glimmer-tput|vllm-glimmer|8013|muse-glimmer|0,2|"
  "glimmer-fp8-1gpu|glimmer-fp8|vllm-glimmer-fp8|8017|muse-glimmer-fp8|0|"
  "llama-glimmer-np4|gguf|llama-glimmer|8015|muse-glimmer-gguf|0|"
  "llama-glimmer-np8|gguf|llama-glimmer|8015|muse-glimmer-gguf|0|LLAMA_GLIMMER_PARALLEL=8"
  "llama-inkling-np4|gguf|llama-inkling|8016|inkling-2-mini-gguf|0|"
  "llama-inkling-np8|gguf|llama-inkling|8016|inkling-2-mini-gguf|0|LLAMA_INKLING_PARALLEL=8 LLAMA_INKLING_CTX=131072"
)

want=("$@")
for stage in "${STAGES[@]}"; do
  IFS='|' read -r name layer service port model gpus envs <<<"$stage"
  if ((${#want[@]})) && [[ " ${want[*]} " != *" $name "* ]]; then continue; fi

  if [[ -f "$stop_file" ]]; then log "STOP file present; halting before $name"; exit 0; fi
  if [[ -n "$(relay inbox 2>/dev/null)" ]]; then
    log "unread relay mail; halting before $name so it can be read first"
    exit 0
  fi
  if [[ "$name" == glimmer-fp8-1gpu ]] && ! grep -q 'RESULT: PASS' "$dequant_log" 2>/dev/null; then
    log "skip $name: FP8 dequantization check has not passed"
    continue
  fi

  waited=0
  while gpus_busy "$gpus"; do
    if ((waited >= max_wait)); then log "GPU $gpus still busy after ${max_wait}s; skipping $name"; continue 2; fi
    [[ -f "$stop_file" ]] && { log "STOP file present; halting"; exit 0; }
    sleep 60
    waited=$((waited + 60))
  done

  log "=== stage $name (layer $layer, GPU $gpus) ${envs:+env: $envs}"
  # shellcheck disable=SC2086
  env ${envs:-} TEST_TAG="$name" ionice -c3 nice -n 19 scripts/test_model.sh "$layer" "$service" "$port" "$model" "$gpus"
  log "=== stage $name exit=$?"
done
log "MATRIX DONE"
