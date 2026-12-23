#!/bin/bash
# The shared ntfy and the Cloudflare tunnel (edge/compose.yaml, docs/REMOTE_ACCESS.md).
#
#   scripts/edge.sh init [--domain <domain>] [--app-env ring=<path>] [--app-env hearth=<path>]
#   scripts/edge.sh up [service...]      ntfy, and cloudflared once edge/tunnel_token exists
#   scripts/edge.sh down | status | logs <service>
#   scripts/edge.sh check [--to-phone]   the access rules, pass or fail per line
#   scripts/edge.sh add-app <name> [--app-env <name>=<path>] | rotate <name|phone> [--app-env ...]
#   scripts/edge.sh notify <title> <message> [--priority 1-5] [--tags a,b] [--click URL]
#   scripts/edge.sh cloudflare [--dry-run] [--delete-tunnel <old>]   tunnel, route, DNS and cache rule by API
#   scripts/edge.sh app-env --app-env <name>=<path>                   write an app's address and token again
#
# Secrets stay in edge/.env and edge/tunnel_token (both git-ignored, mode 600); nothing here prints them.
set -euo pipefail

cd "$(dirname "$0")/.."

ENV_FILE=edge/.env
TOKEN_FILE=edge/tunnel_token
PROJECT=hearth-edge

die() {
    echo "edge: $*" >&2
    exit 1
}

compose() {
    [[ -f "$ENV_FILE" ]] || die "$ENV_FILE is missing; run: scripts/edge.sh init"
    EDGE_UID="$(id -u)" EDGE_GID="$(id -g)" docker compose -p "$PROJECT" --env-file "$ENV_FILE" -f edge/compose.yaml "$@"
}

has_tunnel_token() {
    [[ -s "$TOKEN_FILE" ]]
}

cmd_up() {
    local services=("$@")
    if ((${#services[@]} == 0)); then
        services=(ntfy)
        if has_tunnel_token; then
            services+=(cloudflared)
        else
            echo "edge: no $TOKEN_FILE yet, so only ntfy starts (docs/REMOTE_ACCESS.md, step 3)"
        fi
    fi
    [[ " ${services[*]} " != *" cloudflared "* ]] || has_tunnel_token || die "$TOKEN_FILE is missing or empty"
    [[ "$(stat -c %a "$ENV_FILE")" == 600 ]] || die "$ENV_FILE must be mode 600 (chmod 600 $ENV_FILE)"
    compose up -d --wait --wait-timeout 120 "${services[@]}"
}

cmd_status() {
    compose ps --format 'table {{.Service}}\t{{.Status}}'
    if grep -qx cloudflared < <(compose ps --status running --services); then
        if compose exec -T cloudflared cloudflared tunnel --metrics 127.0.0.1:2000 ready > /dev/null 2>&1; then
            echo "tunnel: connected to Cloudflare"
        else
            echo "tunnel: not connected yet"
        fi
    fi
}

cmd="${1:-}"
if (($# > 0)); then shift; fi
case "$cmd" in
    init | add-app | rotate | check | notify | app-env) exec python3 -I scripts/edge.py "$cmd" "$@" ;;
    # Cloudflare's SDK lives in the project venv (requirements-dev.txt).
    cloudflare) exec .venv/bin/python -I scripts/edge_cloudflare.py "$@" ;;
    up) cmd_up "$@" ;;
    down) compose down ;;
    status) cmd_status ;;
    logs) compose logs --tail 200 -f "${1:?service name}" ;;
    *)
        sed -n '2,12p' "$0" | sed 's/^# \{0,1\}//' >&2
        exit 2
        ;;
esac
