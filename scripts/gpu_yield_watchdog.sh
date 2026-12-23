#!/bin/bash
# Stop one container as soon as any other process starts using the GPUs it holds, so a model
# test never blocks other work on the shared A6000s. Only the named container is ever stopped.
#
#   scripts/gpu_yield_watchdog.sh vllm-glimmer 0,2 &
#   scripts/gpu_yield_watchdog.sh vllm-inkling 0 &
#
# Exits when the container stops by itself or after it has yielded.
set -e

container="${1:?usage: gpu_yield_watchdog.sh <container> <gpu-indexes e.g. 0,2> [interval-seconds]}"
gpus="${2:?usage: gpu_yield_watchdog.sh <container> <gpu-indexes e.g. 0,2> [interval-seconds]}"
interval="${3:-5}"

for tool in docker nvidia-smi; do
    command -v "$tool" > /dev/null || {
        echo "$tool missing" >&2; exit 1
    }
done

cid="$(docker inspect -f '{{.Id}}' "$container")"

# GPU uuids for the watched indexes.
watched=()
while IFS=', ' read -r idx uuid; do
    [[ ",$gpus," == *",$idx,"* ]] && watched+=("$uuid")
done < <(nvidia-smi --query-gpu=index,uuid --format=csv,noheader)

while [[ "$(docker inspect -f '{{.State.Running}}' "$container" 2> /dev/null)" == "true" ]]; do
    while IFS=', ' read -r uuid pid; do
        [[ " ${watched[*]} " == *" $uuid "* ]] || continue
        if ! grep -q "$cid" "/proc/$pid/cgroup" 2> /dev/null; then
            echo "$(date -Is) pid $pid ($(ps -o comm= -p "$pid" 2> /dev/null || echo gone)) is using a watched GPU; stopping $container"
            docker stop "$container"
            exit 0
        fi
    done < <(nvidia-smi --query-compute-apps=gpu_uuid,pid --format=csv,noheader)
    sleep "$interval"
done
echo "$(date -Is) $container is not running; watchdog done"
