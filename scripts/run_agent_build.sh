#!/bin/bash
# Unattended LabBoard build by one local model through OpenCode, start to finish, with metrics.
#   scripts/run_agent_build.sh <tag> <provider/model> <layers> <service> <port> <served-model> <gpus> [hours]
#   GLIMMER_GPTQ_MAX_LEN=131072 scripts/run_agent_build.sh glimmer glimmer-gptq/muse-glimmer-gptq \
#       glimmer-gptq+glimmer-gptq-draft vllm-glimmer-gptq 8018 muse-glimmer-gptq 0 3
# The repo /mnt/nvm/repos/labboard-<tag> must exist (AGENTS.md, opencode.jsonc, a clean tree and a tag `base`). Steps: GPUs free, start the
# server under the GPU watchdog, check it can call tools, snapshot token counters, run `opencode run --auto` with the one-shot prompt
# (hour limit), snapshot again, run the independent gates, write everything to docs/agent_runs/<tag>-<stamp>/, take everything down.
# Priority: the agent runs at nice 19 / idle IO; the run stops itself if .claude/tmp/STOP appears or relay mail arrives (OpenTranscribe first).
set -uo pipefail

tag="${1:?usage: run_agent_build.sh <tag> <provider/model> <layers> <service> <port> <served-model> <gpus> [hours]}"
model="${2:?}"
layers="${3:?}"
service="${4:?}"
port="${5:?}"
served="${6:?}"
gpus="${7:?}"
hours="${8:-3}"

cd "$(dirname "$0")/.." || exit 1
root="$(pwd)"
prefix="${LABBOARD_PREFIX:-labboard}"
repo="/mnt/nvm/repos/$prefix-$tag"
out="docs/agent_runs/${LABBOARD_PREFIX:-labboard}-$tag-$(date +%Y%m%d-%H%M)"
mkdir -p "$out" .claude/tmp
log="$out/run.log"
say() { echo "$(date +%T) $*" | tee -a "$log"; }

gpu_in_use() {
    local idx uuid
    for idx in ${gpus//,/ }; do
        uuid="$(nvidia-smi -i "$idx" --query-gpu=uuid --format=csv,noheader)"
        busy="$(nvidia-smi --query-compute-apps=gpu_uuid --format=csv,noheader)"
        grep -q "$uuid" <<< "$busy" && return 0
    done
    return 1
}

[[ -d "$repo/.git" && -f "$repo/AGENTS.md" && -f "$repo/opencode.jsonc" ]] || {
    say "repo $repo not prepared"; exit 1
}
git -C "$repo" rev-parse -q --verify refs/tags/base > /dev/null || {
    say "tag 'base' missing in $repo"; exit 1
}
[[ -z "$(git -C "$repo" status --porcelain)" ]] || {
    say "$repo has uncommitted changes"; exit 1
}
if gpu_in_use; then
    say "GPU $gpus is in use by another process; not starting"; exit 2
fi
if [[ -f .claude/tmp/STOP || -n "$(relay inbox 2> /dev/null)" ]]; then
    say "STOP file or unread relay mail; not starting"; exit 2
fi

watchdog_pid=""
agent_pid=""
status="finished"
teardown() {
    [[ -n "$agent_pid" ]] && kill -TERM -- "-$agent_pid" 2> /dev/null
    say "teardown"
    (
        cd "$repo" && COMPOSE_PROJECT_NAME="$prefix-$tag" docker compose down >> "$root/$log" 2>&1
        docker compose -p labboard down >> "$root/$log" 2>&1
    ) || true
    docker logs "$service" > "$out/server.container.log" 2>&1 || true
    [[ -n "$watchdog_pid" ]] && kill "$watchdog_pid" 2> /dev/null
    timeout 600 scripts/stack.sh "$layers" stop -t 30 "$service" >> "$log" 2>&1 || true
    timeout 300 scripts/stack.sh "$layers" rm -f "$service" >> "$log" 2>&1 || true
    if gpu_in_use; then say "WARNING: a process is still on GPU $gpus"; else say "GPUs $gpus are free"; fi
}
trap teardown EXIT

say "starting $service ($layers) for $model on GPU $gpus; repo $repo; limit ${hours}h"
timeout 1500 scripts/stack.sh "$layers" --progress plain up -d "$service" >> "$log" 2>&1 || {
    say "server start failed"; exit 3
}
docker update --cpus "${AGENT_CPUS:-12}" --cpu-shares "${AGENT_CPU_SHARES:-256}" "$service" >> "$log" 2>&1 || true
scripts/gpu_yield_watchdog.sh "$service" "$gpus" >> "$log" 2>&1 &
watchdog_pid=$!

start=$SECONDS
until curl -sf "http://127.0.0.1:$port/health" > /dev/null 2>&1; do
    [[ "$(docker inspect -f '{{.State.Running}}' "$service" 2> /dev/null)" == "true" ]] || {
        say "server stopped before becoming healthy"; exit 3
    }
    ((SECONDS - start > 2400)) && {
        say "server not healthy after 2400s"; exit 4
    }
    sleep 10
done
say "server healthy after $((SECONDS - start))s"

tools_out="$(SMOKE_TOOLS=1 scripts/smoke_test.sh "$port" "$served" 2>&1)"
echo "$tools_out" > "$out/tool_smoke.txt"
tool_section="$(sed -n '/== tool call/,$p' <<< "$tools_out")"
if ! grep -q '"name"' <<< "$tool_section"; then
    say "tool-call check failed (see $out/tool_smoke.txt); not starting the agent"
    status="no-tool-calls"
    exit 5
fi
say "tool-call check passed"

python3 -B scripts/agent_run_metrics.py snapshot --port "$port" --out "$out/before.json"
prompt="$(cat "${PROMPT_FILE:-docs/design/labboard_oneshot_prompt.txt}")"
say "agent starting"
# Some models end their turn after one step and summarise. A round is one `opencode run`; while the repo lacks the final README.md and
# docs/PROGRESS.md the agent is continued in the same session with a fixed nudge. Nudges are counted and reported as a metric.
deadline=$((SECONDS + hours * 3600))
max_nudges="${AGENT_MAX_NUDGES:-12}"
nudge_text="Continue with the next unfinished step of the plan in the same session. Do not stop to summarise: stop only after step 8 (README.md and docs/PROGRESS.md) is committed, or after you have failed one step three times and written down what you tried."
nudges=0
rc=0
agent_pid=""
prev_state=""
while :; do
    remaining=$((deadline - SECONDS))
    if ((remaining < 60)); then
        status="time-limit"; break
    fi
    if ((nudges == 0)); then
        round_args=("$prompt")
    else
        round_args=(--continue "$nudge_text")
    fi
    (cd "$repo" && exec setsid nice -n 19 ionice -c3 timeout --signal=TERM "${remaining}s" \
        env COMPOSE_PROJECT_NAME="$prefix-$tag" opencode run --standalone --auto --format json --model "$model" --title "labboard $tag" "${round_args[@]}" \
        >> "$root/$out/events.jsonl" 2>> "$root/$out/agent.err") &
    agent_pid=$!

    while kill -0 "$agent_pid" 2> /dev/null; do
        sleep 60
        if [[ "$(python3 -B scripts/agent_progress_check.py "$out/events.jsonl")" == "loop" ]]; then
            say "agent is repeating the same tool call (stuck loop): stopping it"
            status="stuck-loop"
            kill -TERM -- "-$agent_pid" 2> /dev/null
            break
        fi
        if [[ -f .claude/tmp/STOP || -n "$(relay inbox 2> /dev/null)" ]]; then
            say "STOP file or relay mail: interrupting the agent"
            status="interrupted"
            kill -TERM -- "-$agent_pid" 2> /dev/null
            break
        fi
    done
    wait "$agent_pid" 2> /dev/null
    rc=$?
    agent_pid=""
    [[ "$status" != "finished" ]] && break
    [[ $rc -eq 124 ]] && {
        status="time-limit"; break
    }
    if git -C "$repo" cat-file -e HEAD:README.md 2> /dev/null && git -C "$repo" cat-file -e HEAD:docs/PROGRESS.md 2> /dev/null; then
        break
    fi
    # content hash of every changed or new (untracked, not ignored) file: `git status` alone hides edits inside an untracked folder
    state="$(git -C "$repo" rev-parse HEAD)-$(git -C "$repo" ls-files -z -m -o --exclude-standard | (cd "$repo" && xargs -0 -r sha1sum 2> /dev/null) | md5sum)"
    if [[ "$state" == "$prev_state" ]]; then
        say "agent made no change in the last round: not nudging again"
        status="stalled"
        break
    fi
    prev_state="$state"
    if ((nudges >= max_nudges)); then
        say "nudge limit ($max_nudges) reached"
        status="nudge-limit"
        break
    fi
    nudges=$((nudges + 1))
    say "agent stopped before step 8: nudge $nudges of $max_nudges (continue in the same session)"
done
echo "$nudges" > "$out/nudges.txt"
[[ "$status" == "finished" && $rc -eq 124 ]] && status="time-limit"
say "agent ended: $status (exit $rc, $nudges nudges)"

python3 -B scripts/agent_run_metrics.py snapshot --port "$port" --out "$out/after.json"
(cd "$repo" && opencode stats --json --project . --models --tools --cost > "$root/$out/opencode_stats.json" 2>&1) || true
python3 -B scripts/agent_run_metrics.py report --repo "$repo" --before "$out/before.json" --after "$out/after.json" --base base --out "$out/report.json" | tee -a "$log"
say "running the independent gates"
GATES_OUT="$root/$out" LABBOARD_PREFIX="$prefix" scripts/labboard_gates.sh "$repo" "$tag" 2>&1 | tee "$out/gates.txt" | tee -a "$log"
scripts/page_screenshot.sh http://127.0.0.1:18101/ "$out/frontend_home.png" >> "$log" 2>&1 || say "screenshot failed"
echo "$status" > "$out/status.txt"
say "results in $out"
