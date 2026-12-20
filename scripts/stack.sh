#!/bin/bash
# Run docker compose with the base stack, one model layer and the shared Open WebUI endpoint list.
#
#   scripts/stack.sh glimmer up -d vllm-glimmer open-webui
#   scripts/stack.sh inkling logs -f vllm-inkling
#   scripts/stack.sh glimmer down
set -e

cd "$(dirname "$0")/.."

layer="${1:-}"
if [[ -z "$layer" || ! -f "docker-compose.$layer.yaml" ]]; then
  echo "usage: scripts/stack.sh <layer> <docker compose args>" >&2
  echo "layers: $(ls docker-compose.*.yaml | sed -e 's/docker-compose\.//' -e 's/\.yaml//' | rg -v '^(ollama|webui-endpoints)$' | tr '\n' ' ')" >&2
  exit 1
fi
shift

exec docker compose \
  -f docker-compose.yaml \
  -f "docker-compose.$layer.yaml" \
  -f docker-compose.webui-endpoints.yaml \
  "$@"
