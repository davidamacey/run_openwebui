#!/bin/bash
# Vulnerability gate: fail on HIGH and CRITICAL findings, except those in a reasoned allowlist.
#
# usage: trivy_gate.sh [--allowlist FILE] [--severity LIST] [--ignore-unfixed] [image|fs|config] TARGET
#   image  scan a built image (default)         fs  scan a directory (lockfiles)
#   config scan Dockerfiles and compose files
#
# Allowlist (default scripts/release/trivy-allowlist.txt): one entry per line,
# `CVE-2025-0001 exp:2025-04-01 # reason`, with the expiry in Trivy's .trivyignore syntax. Every entry needs
# both: a line with no reason, no date or a date that has passed is rejected (exit 2). As in Trivy, an entry has
# expired from 00:00 UTC on its date. Blank lines and lines that start with # are comments.
# Exit: 0 clean, 1 findings, 2 unusable input (a gate that cannot run must not look green).
set -euo pipefail

allowlist="scripts/release/trivy-allowlist.txt"
severity="${SCAN_SEVERITY:-HIGH,CRITICAL}"
extra=()
while [[ $# -gt 0 ]]; do
    case "$1" in
        --allowlist)
            allowlist="$2"; shift 2
            ;;
        --severity)
            severity="$2"; shift 2
            ;;
        --ignore-unfixed)
            extra+=(--ignore-unfixed); shift
            ;;
        *) break ;;
    esac
done
mode="image"
if [[ "${1:-}" =~ ^(image|fs|config)$ ]]; then
    mode="$1"
    shift
fi
target="${1:-}"
[[ -n "$target" ]] || {
    echo "usage: trivy_gate.sh [options] [image|fs|config] TARGET" >&2; exit 2
}
command -v trivy > /dev/null || {
    echo "trivy_gate: trivy is not installed" >&2; exit 2
}

entry='^[[:space:]]*([A-Za-z0-9_.:/-]+)[[:space:]]+exp:([0-9]{4}-[0-9]{2}-[0-9]{2})[[:space:]]+#[[:space:]]*[^[:space:]]'
today="$(date -u +%F)"
ignorefile="$(mktemp)"
trap 'rm -f "$ignorefile"' EXIT
if [[ -f "$allowlist" ]]; then
    lineno=0
    while IFS= read -r line || [[ -n "$line" ]]; do
        lineno=$((lineno + 1))
        [[ -z "${line//[[:space:]]/}" || "$line" =~ ^[[:space:]]*# ]] && continue
        where="trivy_gate: $allowlist:$lineno:"
        if [[ ! "$line" =~ $entry ]]; then
            echo "$where expected 'ID exp:YYYY-MM-DD # reason': $line" >&2
            exit 2
        fi
        id="${BASH_REMATCH[1]}"
        expires="${BASH_REMATCH[2]}"
        if [[ "$(date -u -d "$expires" +%F 2> /dev/null)" != "$expires" ]]; then
            echo "$where $expires is not a date" >&2
            exit 2
        fi
        if [[ ! "$expires" > "$today" ]]; then
            echo "$where $id expired on $expires: check for a fix, then remove the line or review it again" >&2
            exit 2
        fi
        echo "$id exp:$expires" >> "$ignorefile"
    done < "$allowlist"
fi

args=(--severity "$severity" --exit-code 1 --ignorefile "$ignorefile" --no-progress)
[[ "$mode" == "config" ]] || args+=(--scanners vuln)
exec trivy "$mode" "${args[@]}" "${extra[@]}" "$target"
