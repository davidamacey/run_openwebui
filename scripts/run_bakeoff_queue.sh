#!/bin/bash
# Run the remaining LabBoard v2 agent builds one after another on GPU 0, then stop. OpenTranscribe has priority: the queue stops
# (and the running build stops itself) on relay mail, on .claude/tmp/STOP, or when GPU 0 is busy.
#   scripts/run_bakeoff_queue.sh [tag ...]      default: every tag below, in order
# Each entry: tag | OpenCode model | compose layers | service | port | served model | env overrides (space separated)
# A build that already has a finished run folder (status.txt, no -attempt suffix) is skipped, so the queue can be restarted.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1

entries=(
    "gemma31b-think|gemma4-31b/gemma4-31b-qat|gemma4|vllm-gemma4-31b-qat|8020|gemma4-31b-qat|"
    "qwen38|qwen38/qwen38-27b-fp8|qwen|vllm-qwen38-fp8|8019|qwen38-27b-fp8|"
    "qwen38-int4|qwen38-int4/qwen38-27b-int4|qwen-int4|vllm-qwen38-int4|8022|qwen38-27b-int4|"
    "glimmer-xhigh|glimmer-gptq/muse-glimmer-gptq|glimmer-gptq+glimmer-gptq-draft|vllm-glimmer-gptq|8018|muse-glimmer-gptq|GLIMMER_GPTQ_MAX_LEN=131072"
    "qwen4|qwen4/qwen4-35b-a3b-int4|qwen4|vllm-qwen4-int4|8023|qwen4-35b-a3b-int4|"
)
log=".claude/tmp/bakeoff_queue.log"
mkdir -p .claude/tmp
say() { echo "$(date +%T) $*" | tee -a "$log"; }

wanted=("$@")
run_active() { pgrep -f "scripts/run_agent_build.s[h]" > /dev/null; }

for entry in "${entries[@]}"; do
    IFS='|' read -r tag model layers service port served envs <<< "$entry"
    if ((${#wanted[@]})) && [[ ! " ${wanted[*]} " == *" $tag "* ]]; then continue; fi
    while run_active; do sleep 60; done
    if [[ -f .claude/tmp/STOP || -n "$(relay inbox 2> /dev/null)" ]]; then
        say "STOP file or relay mail: queue stops before $tag"; exit 0
    fi
    if rg -q . <(ls docs/agent_runs/labboard2-"$tag"-2*/status.txt 2> /dev/null | rg -v attempt); then
        say "$tag already has a finished run: skipped"; continue
    fi
    if [[ ! -d "/mnt/nvm/repos/labboard2-$tag" ]]; then
        say "repo labboard2-$tag missing: skipped (create it with scripts/make_labboard_repo.sh)"; continue
    fi
    say "starting $tag ($model)"
    # shellcheck disable=SC2086
    env LABBOARD_PREFIX=labboard2 PROMPT_FILE=docs/design/labboard2_oneshot_prompt.txt AGENT_CPUS=8 AGENT_CPU_SHARES=128 $envs \
        scripts/run_agent_build.sh "$tag" "$model" "$layers" "$service" "$port" "$served" 0 3 >> ".claude/tmp/agent2_$tag.log" 2>&1
    dir="$(ls -d docs/agent_runs/labboard2-"$tag"-2* 2> /dev/null | rg -v attempt | tail -n 1)"
    if [[ -n "$dir" ]]; then
        env_args=()
        for kv in $envs; do env_args+=(--env "$kv"); done
        # shellcheck disable=SC2086
        env $envs python3 -I scripts/capture_run_settings.py "$dir" "/mnt/nvm/repos/labboard2-$tag" "$layers" "$service" "$model" "${env_args[@]}" >> "$log" 2>&1 || true
        say "$tag finished: $(cat "$dir/status.txt" 2> /dev/null) ($dir)"
    else
        say "$tag produced no run folder (server or GPU not available): queue stops"
        exit 0
    fi
    if [[ "$(cat "$dir/status.txt" 2> /dev/null)" == "interrupted" ]]; then
        say "interrupted: queue stops"; exit 0
    fi
done
say "queue done"
