#!/bin/bash
# Run docker compose with the base stack, one model layer and the shared Open WebUI endpoint list.
#
#   scripts/stack.sh glimmer up -d vllm-glimmer open-webui
#   scripts/stack.sh inkling logs -f vllm-inkling
#   scripts/stack.sh glimmer down
#   scripts/stack.sh glimmer+glimmer-tput up -d vllm-glimmer   # stacked layers
set -e

cd "$(dirname "$0")/.."

layers="${1:-}"
files=()
ok=1
[[ -z "$layers" ]] && ok=0
for layer in ${layers//+/ }; do
    if [[ -f "docker-compose.$layer.yaml" ]]; then
        files+=(-f "docker-compose.$layer.yaml")
    else
        ok=0
    fi
done
if ((! ok)); then
    echo "usage: scripts/stack.sh <layer>[+<layer>...] <docker compose args>" >&2
    echo "layers: $(ls docker-compose.*.yaml | sed -e 's/docker-compose\.//' -e 's/\.yaml//' | rg -v '^(ollama|webui-endpoints)$' | tr '\n' ' ')" >&2
    echo "a '+' stacks layers, e.g. glimmer+glimmer-tput (later layers override earlier ones)" >&2
    exit 1
fi
shift

exec docker compose \
    -f docker-compose.yaml \
    "${files[@]}" \
    -f docker-compose.webui-endpoints.yaml \
    "$@"
