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
#   scripts/hearth.sh dev-ui [port]             # web UI from the fork's source with live reload, against the running Hearth
#   scripts/hearth.sh build-sandbox build|up|down|status   # the coding agent's sandbox (docs/HEARTH_BUILD.md)
#   scripts/hearth.sh transcripts up|down       # with HEARTH_TRANSCRIPTS=1: OpenTranscribe's backend on Hearth's network (docs/HEARTH.md)
#   scripts/hearth.sh photos up|down            # with HEARTH_PHOTOS=1: OpenProcessor's api on Hearth's network (docs/HEARTH.md)
#
# The profile is HEARTH_PROFILE (default one-card; two-card and home are in the registry). .env is read by a
# small parser, never sourced: values with `$` or spaces stay intact and nothing is evaluated.
# HEARTH_AUDIO_ENGINE=shared runs speech to text on OpenTranscribe's audio engine (compose/hearth-engine.yaml).
# HEARTH_SSO=1 puts Hearth behind the home sign-in gate (compose/hearth-sso.yaml); HEARTH_SSO=0 is the way back.
# The local chat model (Glimmer) starts only with HEARTH_LOCAL_CHAT=1; without it the chat runs on Claude and needs no GPU.
set -euo pipefail

cd "$(dirname "$0")/.."

PROJECT=run_openwebui
GENERATED=hearth/generated
SERVICES=(open-webui docling tika searxng hearth-swap hearth-gateway)
LOCAL_CHAT_SERVICE=vllm-glimmer-gptq
BUILD_SERVICES=(hearth-build hearth-build-egress)
GATEWAY_URL="http://127.0.0.1:8032"
SWAP_URL="http://127.0.0.1:8031"
GATE_SECRET=gate/secrets/gate_secret/hearth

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
    lease_defaults
    sound_token_default
}

# OpenSoundRoom's token: from .env, else from the secrets folder of a checkout beside this one, so it needs no copy.
sound_token_default() {
    local file="${OPENSOUNDROOM_TOKEN_FILE:-../OpenSoundRoom/secrets/api_token}"
    [[ -z "${OPENSOUNDROOM_API_TOKEN:-}" && -r "$file" ]] || return 0
    OPENSOUNDROOM_API_TOKEN="$(< "$file")"
    export OPENSOUNDROOM_API_TOKEN
}

# Once the shared lease state exists on this machine, use it without asking: a later plain `up` must not quietly fall back
# to fixed cards. HEARTH_GPU_LEASE_DIR= (set, empty) turns leases off.
lease_defaults() {
    local suite="${HEARTH_SUITE_DIR:-/mnt/nvm/repos/open-suite}"
    [[ -z "${HEARTH_GPU_LEASE_DIR+x}" ]] || return 0
    [[ -f "$suite/state/gpus.json" && -f "$suite/tools/gpu-lease/gpu_lease.py" ]] || return 0
    export HEARTH_GPU_LEASE_DIR="$suite/state" HEARTH_GPU_LEASE_TOOL="$suite/tools/gpu-lease"
}

profile() {
    echo "${HEARTH_PROFILE:-one-card}"
}

local_chat_enabled() {
    [[ "${HEARTH_LOCAL_CHAT:-}" == "1" ]]
}

# The sandbox layer also puts Open WebUI and Glimmer on the sandbox network, so once its key exists every compose call
# includes it: a plain `up` must not recreate them without that network.
build_enabled() {
    [[ -n "${HEARTH_BUILD_KEY:-}" ]]
}

# Status alerts through the shared ntfy (edge/compose.yaml): the gateway joins its network.
shared_ntfy_enabled() {
    [[ "${HEARTH_NTFY_URL:-}" == http://homelab-ntfy/* ]]
}

# Speech to text on OpenTranscribe's shared audio engine (docs/HEARTH.md). Off unless HEARTH_AUDIO_ENGINE=shared.
engine_enabled() {
    [[ "${HEARTH_AUDIO_ENGINE:-}" == "shared" ]]
}

# Everything the engine overlay needs, checked before anything is started or removed. The key is never read here.
engine_check() {
    local network="${HEARTH_ENGINE_NETWORK:-ot-engine-shared}"
    local key="${HEARTH_ENGINE_KEY_FILE:-../OpenTranscribe/secrets/ot_engine_client_hearth}"
    [[ -f "$key" && -r "$key" && -s "$key" ]] \
        || die "HEARTH_AUDIO_ENGINE=shared needs Hearth's client secret; set HEARTH_ENGINE_KEY_FILE in .env (looked for $key)"
    docker network inspect "$network" > /dev/null 2>&1 \
        || die "there is no Docker network $network: start OpenTranscribe with --with-engine-share hearth, or empty HEARTH_AUDIO_ENGINE"
}

# One sign-in through the home gate: Hearth takes the person's name from the gate's headers.
sso_enabled() {
    [[ "${HEARTH_SSO:-}" == "1" ]]
}

# Everything the gate overlay needs, checked before anything is started or removed.
sso_check() {
    local image="${HEARTH_WEBUI_IMAGE:-hearth-webui:v0.14.3-hearth.1}"
    [[ -f "$GATE_SECRET" && -s "$GATE_SECRET" ]] \
        || die "HEARTH_SSO=1 needs the gate's secret for Hearth in $GATE_SECRET (set up the gate first: docs/HEARTH.md)"
    [[ "${HEARTH_PUBLIC_URL:-}" == https://* ]] \
        || die "HEARTH_SSO=1 needs HEARTH_PUBLIC_URL to be Hearth's https:// address on the gate"
    [[ -n "${HEARTH_GATE_LOGOUT_URL:-}" ]] \
        || die "HEARTH_SSO=1 needs HEARTH_GATE_LOGOUT_URL (the gate's sign-out address) in .env"
    # An image without the secret check would ignore it and believe the identity headers from any sender.
    docker run --rm --network none --entrypoint grep "$image" \
        -q WEBUI_AUTH_TRUSTED_SECRET_FILE /app/backend/open_webui/env.py \
        || die "$image does not know WEBUI_AUTH_TRUSTED_SECRET_FILE (or is not built); run scripts/hearth.sh build"
}

# GPU leases (open-suite tools/gpu-lease): image and video models start on the GPU with most room instead of a fixed one.
lease_enabled() {
    [[ -n "${HEARTH_GPU_LEASE_DIR:-}" ]]
}

lease_check() {
    [[ -f "$HEARTH_GPU_LEASE_DIR/gpus.json" ]] \
        || die "$HEARTH_GPU_LEASE_DIR/gpus.json is missing; run on the host: GPU_LEASE_DIR=$HEARTH_GPU_LEASE_DIR python3 <tool>/gpu_lease.py init"
    [[ -f "${HEARTH_GPU_LEASE_TOOL:-}/gpu_lease.py" ]] \
        || die "HEARTH_GPU_LEASE_TOOL must be the folder with gpu_lease.py (open-suite tools/gpu-lease)"
    HEARTH_GPU_LEASE_GID="$(stat -c %g "$HEARTH_GPU_LEASE_DIR")"
    export HEARTH_GPU_LEASE_GID
}

projects_dir() {
    echo "${HEARTH_BUILD_PROJECTS:-/mnt/nvm/repos/hearth-projects}"
}

warn_projects_size() {
    local dir limit="${HEARTH_BUILD_WARN_GB:-50}" kib
    dir="$(projects_dir)"
    [[ -d "$dir" ]] || return 0
    kib="$(du -sk "$dir" 2> /dev/null | cut -f1)"
    echo "hearth: build projects use $((kib / 1024)) MiB in $dir"
    if ((kib > limit * 1024 * 1024)); then
        echo "hearth: warning: the build projects are over $limit GB; clean up $dir" >&2
    fi
}

# For the commands that also work before there is an .env.
load_env_if_present() {
    [[ ! -f .env ]] || load_env .env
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
    local overlays=(hearth hearth-studio)
    if build_enabled; then overlays+=(hearth-build); fi
    if shared_ntfy_enabled; then overlays+=(hearth-ntfy); fi
    if sso_enabled; then overlays+=(hearth-sso); fi
    if engine_enabled; then overlays+=(hearth-engine); fi
    if lease_enabled; then
        lease_check
        overlays+=(hearth-gpu-lease)
    fi
    for layer in "${overlays[@]}"; do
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

# Refuse to start when a process that is not ours holds Glimmer's card (GLIMMER_GPTQ_GPU in profile.env; default GPU 0).
check_gpu_free() {
    command -v nvidia-smi > /dev/null || return 0
    local ids=() name uuid gpu pid id mine
    for name in "$LOCAL_CHAT_SERVICE" "${SERVICES[@]}" hearth-webui; do
        id="$(docker inspect -f '{{.Id}}' "$name" 2> /dev/null || true)"
        [[ -n "$id" ]] && ids+=("$id")
    done
    local card
    card="$(sed -n 's/^GLIMMER_GPTQ_GPU=//p' "$GENERATED/profile.env" 2> /dev/null)"
    card="${card:-0}"
    uuid="$(nvidia-smi --id="$card" --query-gpu=uuid --format=csv,noheader)"
    while IFS=', ' read -r gpu pid; do
        [[ "$gpu" == "$uuid" ]] || continue
        mine=0
        for id in "${ids[@]}"; do
            grep -q "$id" "/proc/$pid/cgroup" 2> /dev/null && mine=1
        done
        # A model container started by llama-swap is also ours.
        grep -q "hearth-m-" "/proc/$pid/cgroup" 2> /dev/null && mine=1
        ((mine)) || die "pid $pid ($(ps -o comm= -p "$pid" 2> /dev/null || echo gone)) is using GPU $card; stop it, move Glimmer (HEARTH_GLIMMER_GPU in .env) or use: up --force"
    done < <(nvidia-smi --query-compute-apps=gpu_uuid,pid --format=csv,noheader)
}

remove_stale_models() {
    docker ps -aq --filter label=hearth.model | xargs -r docker rm -f > /dev/null
}

make_dirs() {
    local data="${HEARTH_DATA:-/mnt/nas/apps/hearth}" cache
    cache="${HEARTH_CACHE_ROOT:-$data/cache}"
    # Created by the invoking user, who is also the gateway's user (HEARTH_UID); Docker would make them root-owned.
    mkdir -p "$data/gateway" "$data/searxng" "$cache"
    # SearXNG signs with this key; made once, readable by the owner only.
    if [[ ! -s "$data/searxng/secret.env" ]]; then
        (umask 077 && printf 'SEARXNG_SECRET=%s\n' "$(openssl rand -hex 32)" > "$data/searxng/secret.env")
    fi
}

cmd_up() {
    local force=0
    if [[ "${1:-}" == "--force" ]]; then force=1; fi
    load_env .env
    [[ -n "${HEARTH_API_KEY:-}" ]] || die "HEARTH_API_KEY is not set in .env"
    if sso_enabled; then sso_check; fi
    if engine_enabled; then engine_check; fi
    render
    local services=("${SERVICES[@]}")
    if local_chat_enabled; then
        ((force)) || check_gpu_free
        services+=("$LOCAL_CHAT_SERVICE")
    fi
    remove_stale_models
    make_dirs
    compose up -d --wait --wait-timeout 900 "${services[@]}"
    echo "hearth: $(profile) profile is up"
    local_chat_enabled || echo "hearth: the local chat model is off (HEARTH_LOCAL_CHAT=1 starts it)"
}

cmd_down() {
    load_env .env
    if [[ -n "${HEARTH_API_KEY:-}" ]]; then
        api POST "$SWAP_URL/api/models/unload" > /dev/null 2>&1 || true
    fi
    local stop=("$LOCAL_CHAT_SERVICE" "${SERVICES[@]}")
    if build_enabled; then stop+=("${BUILD_SERVICES[@]}"); fi
    compose stop "${stop[@]}"
    remove_stale_models
}

cmd_status() {
    load_env .env
    api GET "$GATEWAY_URL/v1/hearth/status" | python3 -I scripts/hearth_status.py
    if command -v nvidia-smi > /dev/null; then
        nvidia-smi --query-gpu=index,name,memory.used,memory.total --format=csv
    fi
    if lease_enabled; then
        GPU_LEASE_DIR="$HEARTH_GPU_LEASE_DIR" python3 -I "$HEARTH_GPU_LEASE_TOOL/gpu_lease.py" status || true
    fi
    if build_enabled; then warn_projects_size; fi
}

cmd_models() {
    load_env_if_present
    python3 -B scripts/hearth_render.py --profile "$(profile)" --list
}

cmd_configure() {
    load_env .env
    exec python3 -I scripts/hearth_configure.py "$@"
}

cmd_dev_ui() {
    load_env .env
    [[ -n "${HEARTH_PUBLIC_URL:-}" ]] || die "HEARTH_PUBLIC_URL is not set in .env"
    local repo src node
    repo="${HEARTH_WEBUI_REPO:-/mnt/nvm/repos/open-webui}"
    # The checkout (main or a worktree) that has our branch; a change saved there shows in the browser at once.
    src="$(git -C "$repo" worktree list --porcelain | awk -v ref="refs/heads/${HEARTH_WEBUI_REF:-feat/media-gallery}" \
        '$1 == "worktree" { dir = $2 } $1 == "branch" && $2 == ref { print dir }')"
    [[ -n "$src" ]] || die "no checkout of ${HEARTH_WEBUI_REF:-feat/media-gallery} under $repo"
    node="${HEARTH_NODE_BIN:-$HOME/.nvm/versions/node/v22.22.0/bin}"
    [[ -x "$node/npm" ]] || die "Node 22 not found at $node (set HEARTH_NODE_BIN); Open WebUI does not build on newer Node"
    echo "hearth: dev UI from $src on port ${1:-5273}, API from $HEARTH_PUBLIC_URL (stop with Ctrl-C)"
    cd "$src"
    PATH="$node:$PATH" WEBUI_BACKEND_URL="$HEARTH_PUBLIC_URL" exec npm run dev -- --port "${1:-5273}" --strictPort
}

cmd_build() {
    load_env .env
    [[ -d "$GENERATED" ]] || render
    compose build hearth-gateway hearth-swap
    bash scripts/hearth_webui_build.sh
}

cmd_build_sandbox() {
    local action="${1:-}" force=0
    [[ "${2:-}" != "--force" ]] || force=1
    load_env .env
    build_enabled || die "HEARTH_BUILD_KEY is not set in .env; run scripts/hearth_env_init.sh <lan-address>"
    [[ -f "$GENERATED/profile.env" ]] || render
    case "$action" in
        build)
            bash scripts/hearth_build_std.sh
            render
            compose build hearth-build
            ;;
        up)
            local_chat_enabled || die "the coding agent runs on the local chat model; set HEARTH_LOCAL_CHAT=1 (it needs a GPU)"
            if sso_enabled; then sso_check; fi
            if engine_enabled; then engine_check; fi
            render
            [[ -f hearth/build/std/KIT_REV ]] || bash scripts/hearth_build_std.sh
            ((force)) || check_gpu_free
            # Made here so they belong to you; the sandbox user is uid 1000, as this account must be.
            mkdir -p "$(projects_dir)"
            compose up -d --wait --wait-timeout 900 hearth-build-egress hearth-build "$LOCAL_CHAT_SERVICE" open-webui
            echo "hearth: the build sandbox is up; now run: scripts/hearth.sh configure --only machine"
            ;;
        down)
            compose stop "${BUILD_SERVICES[@]}"
            ;;
        status)
            compose ps "${BUILD_SERVICES[@]}"
            warn_projects_size
            ;;
        *) die "usage: hearth.sh build-sandbox build|up|down|status" ;;
    esac
}

# The photo app's API joins Hearth's network under the alias the hearth_photos tool uses. Off unless HEARTH_PHOTOS=1;
# HEARTH_PHOTOS_DIR is the OpenProcessor checkout. Only its api container is recreated (--no-deps).
cmd_photos() {
    local action="${1:-}" dir
    load_env .env
    [[ "${HEARTH_PHOTOS:-}" == "1" ]] || die "photos are off; set HEARTH_PHOTOS=1 (and HEARTH_PHOTOS_DIR) in .env"
    dir="${HEARTH_PHOTOS_DIR:-}"
    [[ -f "$dir/docker-compose.yml" ]] || die "HEARTH_PHOTOS_DIR must be the OpenProcessor checkout (docker-compose.yml not found)"
    [[ -f compose/hearth-photos.yaml ]] || die "compose/hearth-photos.yaml is missing"
    local files=(--project-directory "$dir" -f "$dir/docker-compose.yml" -f "$PWD/compose/hearth-photos.yaml")
    case "$action" in
        up)
            docker network inspect run_openwebui_oi_net > /dev/null 2>&1 || die "Hearth's network does not exist yet; run: scripts/hearth.sh up"
            docker compose "${files[@]}" up -d --no-deps api
            ;;
        down) docker compose "${files[@]}" stop api ;;
        *) die "usage: hearth.sh photos up|down" ;;
    esac
}

# OpenTranscribe's backend joins Hearth's network under the alias the hearth_transcripts tool uses. Off unless
# HEARTH_TRANSCRIPTS=1. An OpenTranscribe with APPS_NETWORK set connects itself; `up` then changes nothing.
# Otherwise the container is attached, not recreated, so OpenTranscribe keeps whatever compose files it was
# started with; run `up` again after OpenTranscribe recreates its backend.
cmd_transcripts() {
    local action="${1:-}" container name aliases
    local -a members
    load_env .env
    [[ "${HEARTH_TRANSCRIPTS:-}" == "1" ]] || die "transcripts are off; set HEARTH_TRANSCRIPTS=1 in .env"
    container="${HEARTH_TRANSCRIPTS_CONTAINER:-opentranscribe-backend}"
    [[ "$container" =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] || die "HEARTH_TRANSCRIPTS_CONTAINER is not a container name"
    case "$action" in
        up)
            docker network inspect run_openwebui_oi_net > /dev/null 2>&1 || die "Hearth's network does not exist yet; run: scripts/hearth.sh up"
            # One holder of the name only: a second would answer requests past OpenTranscribe's forwarder.
            mapfile -t members < <(docker ps -q --filter network=run_openwebui_oi_net)
            if ((${#members[@]})); then
                while read -r name aliases; do
                    [[ " $aliases " == *" opentranscribe-api "* ]] || continue
                    echo "${name#/} already answers as opentranscribe-api on Hearth's network"
                    return 0
                done < <(docker inspect --format '{{.Name}} {{with index .NetworkSettings.Networks "run_openwebui_oi_net"}}{{join .Aliases " "}}{{end}}' "${members[@]}")
            fi
            docker network connect --alias opentranscribe-api run_openwebui_oi_net "$container"
            ;;
        down) docker network disconnect run_openwebui_oi_net "$container" ;;
        *) die "usage: hearth.sh transcripts up|down" ;;
    esac
}

cmd="${1:-}"
if (($# > 0)); then shift; fi
case "$cmd" in
    render)
        load_env_if_present
        if [[ "${1:-}" == "--profile" ]]; then render "${2:?profile name}"; else render; fi
        ;;
    build) cmd_build ;;
    dev-ui) cmd_dev_ui "$@" ;;
    up) cmd_up "$@" ;;
    down) cmd_down ;;
    status) cmd_status ;;
    models) cmd_models ;;
    configure) cmd_configure "$@" ;;
    build-sandbox) cmd_build_sandbox "$@" ;;
    photos) cmd_photos "$@" ;;
    transcripts) cmd_transcripts "$@" ;;
    logs)
        load_env .env
        compose logs -f "${1:?service name}" "${@:2}"
        ;;
    *)
        sed -n '2,15p' "$0" | sed 's/^# \{0,1\}//' >&2
        exit 2
        ;;
esac
