#!/bin/bash
# The sign-in gate for the household's apps (gate/compose.yaml, docs/GATE.md).
#
#   scripts/gate.sh init --domain home.<domain> --lan-subnet <range> --bind <address> --email <address>
#   scripts/gate.sh add-user <name> --group Family|Kids|Admins [--group ...] --email <address> [--ask]
#   scripts/gate.sh add-user --test | remove-user <name>
#   scripts/gate.sh add-app <app> [--redirect /callback/path] | rotate <app>
#   scripts/gate.sh render               write the Traefik and Authelia configuration
#   scripts/gate.sh up [service...] | down | status | logs <service>   (`up whoami` shows the test page)
#   scripts/gate.sh check [--no-disruptive]     the live checks G-1 to G-11
#
# Secrets stay in gate/.env, gate/secrets/ and gate/.rendered/ (git-ignored, mode 600); nothing here prints them.
set -euo pipefail

cd "$(dirname "$0")/.."

ENV_FILE=gate/.env
TOKEN_FILE=gate/secrets/cf_dns_token
USERS_FILE=gate/data/authelia/users_database.yml
PROJECT=hearth-gate
# Rendered: Traefik's place on each app's network.
NETWORKS_FILE=gate/.rendered/compose.networks.yaml

die() {
    echo "gate: $*" >&2
    exit 1
}

private() {
    [[ "$(stat -c %a "$1")" == 600 ]] || die "$1 must be mode 600 (chmod 600 $1)"
}

# A hash of a rendered file, as a container label: a changed configuration recreates the container that reads it.
config_sha() {
    if [[ -f "$1" ]]; then
        sha256sum "$1" | cut -c1-16
    else
        echo none
    fi
}

compose() {
    [[ -f "$ENV_FILE" ]] || die "$ENV_FILE is missing; run: scripts/gate.sh init"
    local files=(-f gate/compose.yaml)
    [[ ! -f "$NETWORKS_FILE" ]] || files+=(-f "$NETWORKS_FILE")
    GATE_UID="$(id -u)" GATE_GID="$(id -g)" \
        GATE_TRAEFIK_SHA="$(config_sha gate/.rendered/traefik/traefik.yaml)" \
        GATE_AUTHELIA_SHA="$(config_sha gate/.rendered/authelia/configuration.yml)" \
        GATE_VALKEY_SHA="$(config_sha gate/.rendered/valkey/valkey.conf)" \
        docker compose -p "$PROJECT" --env-file "$ENV_FILE" "${files[@]}" "$@"
}

cmd_up() {
    [[ -f "$ENV_FILE" ]] || die "$ENV_FILE is missing; run: scripts/gate.sh init"
    private "$ENV_FILE"
    [[ -s "$TOKEN_FILE" ]] || die "$TOKEN_FILE is missing or empty (docs/GATE.md, the Cloudflare token)"
    private "$TOKEN_FILE"
    [[ -s "$USERS_FILE" ]] || die "nobody can sign in yet; run: scripts/gate.sh add-user"
    # An app added to gate/apps.yaml since `init` gets its network here.
    python3 -I scripts/gate.py networks
    python3 -I scripts/gate_render.py
    # Authelia's own check, offline, before anything is started or restarted.
    python3 -I scripts/gate.py validate
    compose up -d --wait --wait-timeout 180 "$@"
}

# The test page runs only while the checks do.
cmd_check() {
    compose --profile check up -d --wait --wait-timeout 60 whoami
    trap 'compose --profile check rm --stop --force whoami' EXIT
    python3 -I scripts/gate_check.py "$@"
}

cmd="${1:-}"
if (($# > 0)); then shift; fi
case "$cmd" in
    init | add-user | remove-user | add-app | rotate) exec python3 -I scripts/gate.py "$cmd" "$@" ;;
    render) exec python3 -I scripts/gate_render.py "$@" ;;
    check) cmd_check "$@" ;;
    up) cmd_up "$@" ;;
    down) compose --profile check down ;;
    status) compose ps --format 'table {{.Service}}\t{{.Status}}' ;;
    logs) compose logs --tail 200 -f "${1:?service name}" ;;
    *)
        sed -n '2,13p' "$0" | sed 's/^# \{0,1\}//' >&2
        exit 2
        ;;
esac
