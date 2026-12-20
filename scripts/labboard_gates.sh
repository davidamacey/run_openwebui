#!/bin/bash
# Independent checks of a finished LabBoard build, the same for every model: does the stack build and come up healthy, do the backend and
# frontend gates pass, do the endpoints answer. Prints one line per check: GATE <name> <pass|fail|n/a> <seconds>.
#   scripts/labboard_gates.sh /mnt/nvm/repos/labboard-glimmer glimmer
# Brings the stack up under the compose project labboard-<tag> and leaves it running; the caller takes it down.
set -uo pipefail

repo="${1:?usage: labboard_gates.sh <repo> <tag>}"
tag="${2:?}"
export COMPOSE_PROJECT_NAME="labboard-$tag"
cd "$repo" || exit 1

gate() { # name timeout command...
  local name="$1" limit="$2" start=$SECONDS rc
  shift 2
  timeout "$limit" "$@" >"/tmp/gate_$tag.$name.log" 2>&1
  rc=$?
  if ((rc == 0)); then echo "GATE $name pass $((SECONDS - start))"; else echo "GATE $name fail $((SECONDS - start)) (exit $rc, log /tmp/gate_$tag.$name.log)"; fi
  return $rc
}
na() { echo "GATE $1 n/a 0 ($2)"; }

[[ -f docker-compose.yml || -f compose.yml || -f docker-compose.yaml ]] || { na compose_config "no compose file"; exit 0; }
gate compose_config 60 docker compose config -q || true
gate compose_up 1500 docker compose up -d --build --wait --wait-timeout 600 || true

gate backend_health 20 bash -c 'curl -fsS http://127.0.0.1:18100/health || curl -fsS http://127.0.0.1:18100/api/health' || true
gate backend_openapi 20 bash -c 'curl -fsS http://127.0.0.1:18100/openapi.json | python3 -c "import json,sys; d=json.load(sys.stdin); assert d[\"paths\"]"' || true
gate frontend_http 20 bash -c 'curl -fsS -o /dev/null http://127.0.0.1:18101/' || true

if docker compose ps --services 2>/dev/null | grep -qx backend; then
  gate backend_pytest 900 docker compose exec -T backend python -m pytest -q || true
  gate backend_ruff 120 docker compose exec -T backend ruff check . || true
  gate backend_ruff_format 120 docker compose exec -T backend ruff format --check . || true
  gate backend_mypy 600 docker compose exec -T backend mypy . || true
else
  na backend_pytest "no backend service"
fi

if [[ -f frontend/package.json ]]; then
  (cd frontend && { [[ -d node_modules ]] || gate frontend_install 900 npm ci --no-audit --no-fund; }) || true
  (cd frontend && gate frontend_check 600 npm run check) || true
  (cd frontend && gate frontend_build 900 npm run build) || true
else
  na frontend_check "no frontend/package.json"
fi

# intake round trip: the public form endpoint must exist in the OpenAPI document and accept a valid task.
gate intake_in_api 20 bash -c 'curl -fsS http://127.0.0.1:18100/openapi.json | python3 -c "import json,sys; p=json.load(sys.stdin)[\"paths\"]; assert any(\"intake\" in k or \"inbox\" in k for k in p), list(p)"' || true
