#!/bin/bash
# One full test cycle for a model layer: check the GPUs are free, start the container under the
# GPU watchdog with a CPU cap, wait for health, run the smoke test and the evaluation, save the
# results, then take the container down and check the GPUs are free again. Always tears down.
#
#   scripts/test_model.sh inkling vllm-inkling 8014 inkling-2-mini 0
#   scripts/test_model.sh glimmer vllm-glimmer 8013 muse-glimmer 0,2
#   TEST_TAG=tput scripts/test_model.sh glimmer+glimmer-tput vllm-glimmer 8013 muse-glimmer 0,2
# TEST_TAG is added to the result file names so tuned runs are kept apart. EVAL_ONLY=imgfmt,cluster limits
# the evaluation to those groups; EVAL_CROPS sets how many labeled crops the crop groups use (default 40). TEST_CPUS / TEST_CPU_SHARES set the container CPU cap and weight
# (defaults 8 and 128: low priority, so other projects keep the machine).
set -eEuo pipefail

layer="${1:?usage: test_model.sh <layer> <service> <port> <served-model> <gpu-indexes>}"
service="${2:?}"
port="${3:?}"
model="${4:?}"
gpus="${5:?}"
health_wait="${HEALTH_WAIT:-2400}"
cpus="${TEST_CPUS:-8}"

cd "$(dirname "$0")/.."
export PYTHONDONTWRITEBYTECODE=1
out="docs/test_results"
tmp=".claude/tmp"
stamp="$(date +%Y%m%d-%H%M)${TEST_TAG:+-$TEST_TAG}"
mkdir -p "$out" "$tmp"
log="$out/$model-$stamp.log"
watchdog_pid=""

say() { echo "$(date +%T) $*" | tee -a "$log"; }

gpu_in_use() {
    local idx uuid
    for idx in ${gpus//,/ }; do
        uuid="$(nvidia-smi -i "$idx" --query-gpu=uuid --format=csv,noheader)"
        busy="$(nvidia-smi --query-compute-apps=gpu_uuid --format=csv,noheader)"
        if grep -q "$uuid" <<< "$busy"; then
            return 0
        fi
    done
    return 1
}

teardown() {
    docker logs "$service" > "$out/$model-$stamp.container.log" 2>&1 || true
    say "container log saved to $out/$model-$stamp.container.log"
    say "teardown: stopping $service"
    [[ -n "$watchdog_pid" ]] && kill "$watchdog_pid" 2> /dev/null || true
    timeout 600 scripts/stack.sh "$layer" stop -t 30 "$service" >> "$log" 2>&1 || say "stop timed out"
    timeout 300 scripts/stack.sh "$layer" rm -f "$service" >> "$log" 2>&1 || say "rm timed out"
    if gpu_in_use; then say "WARNING: a process is still on GPU $gpus"; else say "GPUs $gpus are free"; fi
}

on_error() {
    say "FAILED (exit $1) at line $2: $BASH_COMMAND"
    docker inspect -f 'container state: status={{.State.Status}} exit={{.State.ExitCode}} oom_killed={{.State.OOMKilled}} error={{.State.Error}}' "$service" 2>&1 | tee -a "$log" || true
    nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader 2>&1 | tee -a "$log" || true
}

if gpu_in_use; then
    say "GPU $gpus is in use by another process; not starting"
    exit 2
fi
trap teardown EXIT
trap 'on_error $? $LINENO' ERR

say "starting $service (layer $layer) on GPU $gpus"
timeout 1500 scripts/stack.sh "$layer" --progress plain up -d "$service" >> "$log" 2>&1
docker update --cpus "$cpus" --cpu-shares "${TEST_CPU_SHARES:-128}" "$service" >> "$log" 2>&1 || say "cpu cap failed"
scripts/gpu_yield_watchdog.sh "$service" "$gpus" >> "$log" 2>&1 &
watchdog_pid=$!

say "waiting up to ${health_wait}s for health"
start=$SECONDS
until curl -sf "http://127.0.0.1:$port/health" > /dev/null 2>&1; do
    if [[ "$(docker inspect -f '{{.State.Running}}' "$service" 2> /dev/null)" != "true" ]]; then
        say "container stopped before becoming healthy (full log is saved next to this file)"
        docker inspect -f 'container state: status={{.State.Status}} exit={{.State.ExitCode}} oom_killed={{.State.OOMKilled}}' "$service" 2>&1 | tee -a "$log" || true
        docker logs "$service" 2>&1 | grep -E 'ERROR|Error|error:|Traceback|ValueError|RuntimeError' | tail -n 8 | tee -a "$log" || true
        exit 3
    fi
    if ((SECONDS - start > health_wait)); then
        say "not healthy after ${health_wait}s"
        docker logs --tail 40 "$service" 2>&1 | tee -a "$log" || true
        exit 4
    fi
    sleep 10
done
say "healthy after $((SECONDS - start))s"
docker logs "$service" 2>&1 | grep -iE 'KV cache size|Maximum concurrency|Model loading took|torch.compile took|graph capturing' | tail -n 8 | tee -a "$log" || true
nvidia-smi --query-gpu=index,memory.used,memory.total --format=csv,noheader | tee -a "$log"

python3 -B scripts/make_test_image.py "$tmp/eval_images"
say "smoke test"
scripts/smoke_test.sh "$port" "$model" "$tmp/eval_images/chart.png" 2>&1 | tee -a "$log"
say "evaluation"
timeout 3600 python3 -B scripts/model_eval.py --port "$port" --model "$model" \
    --images "$tmp/eval_images" ${EVAL_ONLY:+--only ${EVAL_ONLY//,/ }} ${EVAL_CROPS:+--crops $EVAL_CROPS} --out "$out/$model-$stamp.json" 2>&1 | tee -a "$log"
say "results saved to $out/$model-$stamp.json"
