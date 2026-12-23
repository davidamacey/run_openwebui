#!/bin/bash
# Independent checks of a finished LabBoard build, the same for every model, on a FRESH CLONE of the committed state (so anything the agent
# relied on but never committed shows up as a failure). Prints one line per check: GATE <name> <pass|fail|n/a> <seconds>.
#   scripts/labboard_gates.sh /mnt/nvm/repos/labboard-glimmer glimmer
# Brings the stack up under the compose project labboard-<tag> and leaves it running; the caller takes it down.
set -uo pipefail

script_dir="$(cd "$(dirname "$0")" && pwd)"
repo="${1:?usage: labboard_gates.sh <repo> <tag>}"
tag="${2:?}"
export COMPOSE_PROJECT_NAME="${LABBOARD_PREFIX:-labboard}-$tag"
work="$(mktemp -d "/tmp/gate_${tag}_XXXX")"
clone="$work/repo"
venv="$work/venv"
git clone -q "$repo" "$clone" || {
    echo "GATE fresh_clone fail 0"; exit 1
}
echo "GATE fresh_clone pass 0 ($clone)"
cd "$clone" || exit 1

gate() { # name timeout command...
    local name="$1" limit="$2" start=$SECONDS rc
    shift 2
    timeout "$limit" "$@" > "$work/$name.log" 2>&1
    rc=$?
    if ((rc == 0)); then echo "GATE $name pass $((SECONDS - start))"; else echo "GATE $name fail $((SECONDS - start)) (exit $rc, log $work/$name.log)"; fi
    return $rc
}
na() { echo "GATE $1 n/a 0 ($2)"; }

# The agent may leave its own stack running (default project name or ours); clear both so ports 18100/18101 are free.
(cd "$repo" && {
    docker compose -p labboard down
    docker compose down
} > /dev/null 2>&1) || true

[[ -f docker-compose.yml || -f compose.yml || -f docker-compose.yaml ]] || {
    na compose_config "no compose file"; exit 0
}
gate compose_config 60 docker compose config -q || true
gate compose_up 1500 docker compose up -d --build --wait --wait-timeout 600 || true
gate backend_health 20 bash -c 'curl -fsS http://127.0.0.1:18100/health || curl -fsS http://127.0.0.1:18100/api/health' || true
gate backend_openapi 20 bash -c 'curl -fsS http://127.0.0.1:18100/openapi.json | python3 -c "import json,sys; d=json.load(sys.stdin); assert d[\"paths\"]"' || true
gate frontend_http 20 bash -c 'curl -fsS -o /dev/null http://127.0.0.1:18101/' || true
# HTTP 200 is not enough: an nginx default page also answers 200. The page must be the app (SvelteKit assets referenced, no nginx welcome text).
gate frontend_serves_app 20 bash -c 'b=$(curl -fsS http://127.0.0.1:18101/); ! grep -q "Welcome to nginx" <<<"$b" && grep -qE "_app/|<script" <<<"$b"' || true
gate intake_in_api 20 bash -c 'curl -fsS http://127.0.0.1:18100/openapi.json | python3 -c "import json,sys; p=json.load(sys.stdin)[\"paths\"]; assert any(\"intake\" in k or \"inbox\" in k for k in p), list(p)"' || true

# v2 spec repos: seed the demo data and run the acceptance checks (API contract, page elements, colour test); the score is printed as ACCEPTANCE n/m.
if [[ -f SPEC.md ]]; then
    accdir="${GATES_OUT:-$work}"
    start=$SECONDS
    python3 -B "$script_dir/labboard_acceptance.py" --api http://127.0.0.1:18100 --frontend http://127.0.0.1:18101 --out-dir "$accdir/acceptance" --compose-dir "$clone" > "$work/acceptance.log" 2>&1
    cp "$work/acceptance.log" "$accdir/acceptance.txt" 2> /dev/null || true
    echo "GATE acceptance info $((SECONDS - start)) ($(grep -o 'ACCEPTANCE [0-9]*/[0-9]*' "$work/acceptance.log" || echo 'ACCEPTANCE failed to run'))"
fi

if [[ -f backend/pyproject.toml ]]; then
    gate backend_install 900 bash -c "python3 -m venv '$venv' && ('$venv/bin/pip' install -q -e 'backend[dev]' || '$venv/bin/pip' install -q -e backend pytest pytest-asyncio ruff mypy httpx)" || true
    dirs=""
    for d in app tests alembic; do [[ -d "backend/$d" ]] && dirs="$dirs $d"; done
    gate backend_ruff 120 bash -c "cd backend && '$venv/bin/ruff' check $dirs" || true
    gate backend_ruff_format 120 bash -c "cd backend && '$venv/bin/ruff' format --check $dirs" || true
    gate backend_mypy 600 bash -c "cd backend && '$venv/bin/mypy' $dirs" || true
    # Tests need the compose database; reach it on the compose network (its host port is not published) with the credentials from the compose file.
    dburl="$(docker compose config --format json 2> /dev/null | python3 -c '
import json,subprocess,sys
c=json.load(sys.stdin); e=c["services"]["db"].get("environment",{})
cid=subprocess.run(["docker","compose","ps","-q","db"],capture_output=True,text=True).stdout.strip()
ip=subprocess.run(["docker","inspect","-f","{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}",cid],capture_output=True,text=True).stdout.strip()
print("postgresql+asyncpg://%s:%s@%s:5432/%s_test" % (e.get("POSTGRES_USER","postgres"),e.get("POSTGRES_PASSWORD",""),ip,e.get("POSTGRES_DB","labboard")))' 2> /dev/null)"
    gate backend_pytest 900 bash -c "cd backend && TEST_DATABASE_URL='$dburl' '$venv/bin/python' -m pytest -q" || true
else
    na backend_pytest "no backend/pyproject.toml"
fi

if [[ -f frontend/package.json ]]; then
    (cd frontend && gate frontend_install 900 npm ci --no-audit --no-fund) || true
    (cd frontend && gate frontend_check 600 npm run check) || true
    (cd frontend && gate frontend_build 900 npm run build) || true
else
    na frontend_check "no frontend/package.json"
fi
echo "GATE_WORKDIR $work"
