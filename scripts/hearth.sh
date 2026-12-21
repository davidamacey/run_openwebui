#!/bin/bash
# Hearth: start, stop and inspect the stack from one registry (hearth/registry.yaml).
#
#   scripts/hearth.sh render [--profile NAME]   # registry -> hearth/generated/
#   scripts/hearth.sh build                     # gateway and llama-swap images, then the Open WebUI image
#   scripts/hearth.sh up [--force]              # render, clean stale model containers, start, wait until healthy
#   scripts/hearth.sh down                      # unload every model, stop the Hearth services
#   scripts/hearth.sh status                    # status feed (image, video, speech, transcription) and nvidia-smi
#   scripts/hearth.sh models                    # every model of the profile and whether it can start
#   scripts/hearth.sh configure [args]          # apply the generated settings to Open WebUI
#   scripts/hearth.sh logs <service> [args]     # docker compose logs -f
#
# The profile is HEARTH_PROFILE (default one-card; two-card and home are in the registry). .env is read by a
# small parser, never sourced: values with `$` or spaces stay intact and nothing is evaluated.
set -euo pipefail

cd "$(dirname "$0")/.."

PROJECT=run_openwebui
GENERATED=hearth/generated
SERVICES=(vllm-glimmer-gptq open-webui docling tika hearth-swap hearth-gateway)
GATEWAY_URL="http://127.0.0.1:8032"
SWAP_URL="http://127.0.0.1:8031"

die() {
    echo "hearth: $*" >&2
    exit 1
}

# Export KEY=VALUE lines of a file (keys already set in the environment are kept); one pair of surrounding quotes is removed; comments and blank lines are skipped.
load_env() {
    local file="$1" line key value
    [[ -f "$file" ]] || die "$file is missing"
    while IFS= read -r line || [[ -n "$line" ]]; do
        [[ "$line" =~ ^[[:space:]]*(export[[:space:]]+)?([A-Za-z_][A-Za-z0-9_]*)=(.*)$ ]] || continue
        key="${BASH_REMATCH[2]}"
        value="${BASH_REMATCH[3]}"
        if [[ "$value" =~ ^\"(.*)\"$ || "$value" =~ ^\'(.*)\'$ ]]; then
            value="${BASH_REMATCH[1]}"
        fi
        # A value already in the environment wins over the file, as with docker compose: HEARTH_PROFILE=home scripts/hearth.sh up
        [[ -z "${!key+x}" ]] || continue
        export "$key=$value"
    done < "$file"
}

profile() {
    echo "${HEARTH_PROFILE:-one-card}"
}

render() {
    python3 -B scripts/hearth_render.py --profile "${1:-$(profile)}"
}

compose() {
    local files=(-f docker-compose.yaml) layer
    local layers
    layers="$(sed -n 's/^HEARTH_GLIMMER_LAYERS=//p' "$GENERATED/profile.env")"
    [[ -n "$layers" ]] || die "$GENERATED/profile.env has no HEARTH_GLIMMER_LAYERS; run: scripts/hearth.sh render"
    for layer in ${layers//+/ }; do
        [[ -f "compose/$layer.yaml" ]] || die "compose/$layer.yaml is missing"
        files+=(-f "compose/$layer.yaml")
    done
    for layer in hearth hearth-studio; do
        [[ -f "compose/$layer.yaml" ]] || die "compose/$layer.yaml is missing"
        files+=(-f "compose/$layer.yaml")
    done
    HEARTH_UID="$(id -u)" HEARTH_GID="$(id -g)" docker compose -p "$PROJECT" \
        --env-file .env --env-file "$GENERATED/profile.env" "${files[@]}" "$@"
}

# Authenticated curl: the key goes through a config on stdin, not onto the command line.
api() {
    local method="$1" url="$2"
    printf 'header = "Authorization: Bearer %s"\n' "$HEARTH_API_KEY" \
        | curl -sS --max-time 15 -K - -X "$method" "$url"
}

# Refuse to start when a process that is not ours holds GPU 0 (a model load would fail or push it out).
check_gpu_free() {
    command -v nvidia-smi > /dev/null || return 0
    local ids=() name uuid gpu pid id mine
    for name in "${SERVICES[@]}" hearth-webui; do
        id="$(docker inspect -f '{{.Id}}' "$name" 2> /dev/null || true)"
        [[ -n "$id" ]] && ids+=("$id")
    done
    uuid="$(nvidia-smi --id=0 --query-gpu=uuid --format=csv,noheader)"
    while IFS=', ' read -r gpu pid; do
        [[ "$gpu" == "$uuid" ]] || continue
        mine=0
        for id in "${ids[@]}"; do
            grep -q "$id" "/proc/$pid/cgroup" 2> /dev/null && mine=1
        done
        # A model container started by llama-swap is also ours.
        grep -q "hearth-m-" "/proc/$pid/cgroup" 2> /dev/null && mine=1
        ((mine)) || die "pid $pid ($(ps -o comm= -p "$pid" 2> /dev/null || echo gone)) is using GPU 0; stop it or use: up --force"
    done < <(nvidia-smi --query-compute-apps=gpu_uuid,pid --format=csv,noheader)
}

remove_stale_models() {
    docker ps -aq --filter label=hearth.model | xargs -r docker rm -f > /dev/null
}

make_dirs() {
    local data="${HEARTH_DATA:-/mnt/nas/apps/hearth}" cache
    cache="${HEARTH_CACHE_ROOT:-$data/cache}"
    # Created by the invoking user, who is also the gateway's user (HEARTH_UID); Docker would make them root-owned.
    mkdir -p "$data/gateway" "$cache"
}

cmd_up() {
    local force=0
    if [[ "${1:-}" == "--force" ]]; then force=1; fi
    load_env .env
    [[ -n "${HEARTH_API_KEY:-}" ]] || die "HEARTH_API_KEY is not set in .env"
    render
    ((force)) || check_gpu_free
    remove_stale_models
    make_dirs
    compose up -d --wait --wait-timeout 900 "${SERVICES[@]}"
    echo "hearth: $(profile) profile is up"
}

cmd_down() {
    load_env .env
    if [[ -n "${HEARTH_API_KEY:-}" ]]; then
        api POST "$SWAP_URL/api/models/unload" > /dev/null 2>&1 || true
    fi
    compose stop "${SERVICES[@]}"
    remove_stale_models
}

cmd_status() {
    load_env .env
    api GET "$GATEWAY_URL/v1/hearth/status" | python3 -I scripts/hearth_status.py
    if command -v nvidia-smi > /dev/null; then
        nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv
    fi
}

cmd_models() {
    python3 -B scripts/hearth_render.py --profile "$(profile)" --list
}

cmd_configure() {
    load_env .env
    exec python3 -I scripts/hearth_configure.py "$@"
}

cmd_build() {
    load_env .env
    [[ -d "$GENERATED" ]] || render
    compose build hearth-gateway hearth-swap
    bash scripts/hearth_webui_build.sh
}

cmd="${1:-}"
if (($# > 0)); then shift; fi
case "$cmd" in
    render)
        if [[ "${1:-}" == "--profile" ]]; then render "${2:?profile name}"; else render; fi
        ;;
    build) cmd_build ;;
    up) cmd_up "$@" ;;
    down) cmd_down ;;
    status) cmd_status ;;
    models) cmd_models ;;
    configure) cmd_configure "$@" ;;
    logs)
        load_env .env
        compose logs -f "${1:?service name}" "${@:2}"
        ;;
    *)
        sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//' >&2
        exit 2
        ;;
esac
