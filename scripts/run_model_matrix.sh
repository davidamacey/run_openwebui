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
        busy="$(nvidia-smi --query-compute-apps=gpu_uuid --format=csv,noheader)"
        grep -q "$uuid" <<< "$busy" && return 0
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
    # second round: clean re-runs of the two reference stages on the corrected crop data (-v2), tuned and
    # multi-GPU variants, then unthrottled capacity runs
    "glimmer-bf16-tp2-drafter-v2|glimmer|vllm-glimmer|8013|muse-glimmer|0,2|"
    "glimmer-bf16-tp2-imaging-n156|glimmer|vllm-glimmer|8013|muse-glimmer|0,2|EVAL_ONLY=imgfmt EVAL_CROPS=156"
    "glimmer-fp8-1gpu-v2|glimmer-fp8|vllm-glimmer-fp8|8017|muse-glimmer-fp8|0|"
    "glimmer-bf16-tp2-fast|glimmer+glimmer-fast|vllm-glimmer|8013|muse-glimmer|0,2|"
    "glimmer-bf16-tp2-fast-plus|glimmer+glimmer-fast|vllm-glimmer|8013|muse-glimmer|0,2|GLIMMER_PERF_MODE=throughput GLIMMER_MM_ENCODER_TP=data GLIMMER_API_SERVERS=2"
    "glimmer-fp8-dp2|glimmer-fp8+glimmer-fp8-dp2|vllm-glimmer-fp8|8017|muse-glimmer-fp8|0,2|"
    # third round: per-class labeling study (flat class list vs described catalog) and a per-class image-format re-run
    "glimmer-bf16-tp2-labels|glimmer|vllm-glimmer|8013|muse-glimmer|0,2|EVAL_ONLY=catalog EVAL_CROPS=156"
    "glimmer-bf16-tp2-imaging-n156-v2|glimmer|vllm-glimmer|8013|muse-glimmer|0,2|EVAL_ONLY=imgfmt EVAL_CROPS=156"
    "llama-glimmer-labels|gguf|llama-glimmer|8015|muse-glimmer-gguf|0|EVAL_ONLY=catalog EVAL_CROPS=156"
    # fourth round: community GPTQ INT4 (vLLM, one card) with and without Meta's drafter, same data as the FP8 runs
    "glimmer-gptq-1gpu|glimmer-gptq|vllm-glimmer-gptq|8018|muse-glimmer-gptq|0|EVAL_ONLY=chat,batch,vision,killboy,tput"
    "glimmer-gptq-draft-1gpu|glimmer-gptq+glimmer-gptq-draft|vllm-glimmer-gptq|8018|muse-glimmer-gptq|0|EVAL_ONLY=chat,batch,vision,killboy,tput"
    # fifth round: native video input, then llama.cpp context sizes with one slot (VRAM is logged after load)
    "glimmer-gptq-draft-video|glimmer-gptq+glimmer-gptq-draft|vllm-glimmer-gptq|8018|muse-glimmer-gptq|0|EVAL_ONLY=video"
    "llama-glimmer-video|gguf|llama-glimmer|8015|muse-glimmer-gguf|0|EVAL_ONLY=video LLAMA_GLIMMER_PARALLEL=1"
    "llama-glimmer-np1-ctx262k|gguf|llama-glimmer|8015|muse-glimmer-gguf|0|EVAL_ONLY=chat,video LLAMA_GLIMMER_PARALLEL=1 LLAMA_GLIMMER_CTX=262144"
    "llama-glimmer-np1-ctx524k|gguf|llama-glimmer|8015|muse-glimmer-gguf|0|EVAL_ONLY=chat LLAMA_GLIMMER_PARALLEL=1 LLAMA_GLIMMER_CTX=524288"
    "llama-glimmer-np1-ctx1m|gguf|llama-glimmer|8015|muse-glimmer-gguf|0|EVAL_ONLY=chat LLAMA_GLIMMER_PARALLEL=1 LLAMA_GLIMMER_CTX=1048576"
    # sixth round: other families on one card for comparison (same chat, labeling, vision and throughput groups)
    "qwen38-fp8-1gpu|qwen|vllm-qwen38-fp8|8019|qwen38-27b-fp8|0|EVAL_ONLY=chat,batch,vision,killboy,tput"
    "gemma4-31b-qat-1gpu|gemma4|vllm-gemma4-31b-qat|8020|gemma4-31b-qat|0|EVAL_ONLY=chat,batch,vision,killboy,tput"
    "gemma4-12b-qat-1gpu|gemma4|vllm-gemma4-12b-qat|8021|gemma4-12b-qat|0|EVAL_ONLY=chat,batch,vision,killboy,tput"
    "glimmer-bf16-tp2-fast-capacity|glimmer+glimmer-fast|vllm-glimmer|8013|muse-glimmer|0,2|TEST_CPUS=24 TEST_CPU_SHARES=1024"
    "glimmer-fp8-1gpu-capacity|glimmer-fp8|vllm-glimmer-fp8|8017|muse-glimmer-fp8|0|TEST_CPUS=16 TEST_CPU_SHARES=1024"
)

want=("$@")
for stage in "${STAGES[@]}"; do
    IFS='|' read -r name layer service port model gpus envs <<< "$stage"
    if ((${#want[@]})) && [[ " ${want[*]} " != *" $name "* ]]; then continue; fi

    if [[ -f "$stop_file" ]]; then
        log "STOP file present; halting before $name"; exit 0
    fi
    if [[ -n "$(relay inbox 2> /dev/null)" ]]; then
        log "unread relay mail; halting before $name so it can be read first"
        exit 0
    fi
    if [[ "$name" == glimmer-fp8-1gpu ]] && ! grep -q 'RESULT: PASS' "$dequant_log" 2> /dev/null; then
        log "skip $name: FP8 dequantization check has not passed"
        continue
    fi

    # Capacity runs use normal CPU weight, so they only start while the machine is quiet.
    if [[ "$name" == *-capacity ]]; then
        load="$(cut -d' ' -f1 /proc/loadavg)"
        if awk -v l="$load" -v m="${MATRIX_CAPACITY_MAX_LOAD:-20}" 'BEGIN { exit !(l > m) }'; then
            log "skip $name: load $load is above ${MATRIX_CAPACITY_MAX_LOAD:-20}"
            continue
        fi
    fi

    waited=0
    while gpus_busy "$gpus"; do
        if ((waited >= max_wait)); then
            log "GPU $gpus still busy after ${max_wait}s; skipping $name"; continue 2
        fi
        [[ -f "$stop_file" ]] && {
            log "STOP file present; halting"; exit 0
        }
        sleep 60
        waited=$((waited + 60))
    done

    log "=== stage $name (layer $layer, GPU $gpus) ${envs:+env: $envs}"
    # shellcheck disable=SC2086
    env ${envs:-} TEST_TAG="$name" ionice -c3 nice -n 19 scripts/test_model.sh "$layer" "$service" "$port" "$model" "$gpus"
    log "=== stage $name exit=$?"
done
log "MATRIX DONE"
