#!/bin/bash
# Bring up each finished LabBoard build from a throw-away clone, seed it, run scripts/app_tour.py against it and take it down again.
#   scripts/make_tours.sh [tag ...]       default: every labboard2-<tag> run folder without a tour
# Ports 18400/18401 and the project name labboard2-tour keep it apart from the agent runs (18100/18101) and the viewing copy (18300/18301).
# Run it when no agent build is running: building the images is CPU work and OpenTranscribe has priority.
set -uo pipefail
cd "$(dirname "$0")/.." || exit 1
root="$(pwd)"
wanted=("$@")
for dir in docs/agent_runs/labboard2-*-2*; do
    [[ -f "$dir/status.txt" ]] || continue
    [[ "$dir" == *attempt* ]] && continue
    [[ -f "$dir/tour/tour.json" ]] && continue
    tag="$(basename "$dir" | sed -e 's/^labboard2-//' -e 's/-2[0-9]\{7\}-[0-9]\{4\}.*$//')"
    if ((${#wanted[@]})) && [[ ! " ${wanted[*]} " == *" $tag "* ]]; then continue; fi
    repo="/mnt/nvm/repos/labboard2-$tag"
    [[ -d "$repo" ]] || continue
    work="$root/.claude/tmp/tour_$tag"
    rm -rf "$work"
    git clone -q "$repo" "$work" || continue
    [[ -f "$work/docker-compose.yml" ]] || {
        echo "$tag: no docker-compose.yml, no tour"; continue
    }
    sed -i -e 's/18100/18400/g' -e 's/18101/18401/g' -e 's/^name:.*/name: labboard2-tour/' "$work/docker-compose.yml"
    echo "$tag: starting"
    (
        cd "$work" && cp -n .env.example .env 2> /dev/null
        COMPOSE_PROJECT_NAME=labboard2-tour LABBOARD_BIND=127.0.0.1 timeout 900 nice -n 19 docker compose up -d --build > "$root/.claude/tmp/tour_$tag.log" 2>&1
    )
    for _ in $(seq 1 60); do
        curl -sf http://127.0.0.1:18400/health > /dev/null 2>&1 && break
        sleep 3
    done
    (cd "$work" && COMPOSE_PROJECT_NAME=labboard2-tour docker compose exec -T backend python -m app.seed_homelab >> "$root/.claude/tmp/tour_$tag.log" 2>&1)
    nice -n 19 python3 -B scripts/app_tour.py http://127.0.0.1:18401 "$dir/tour" --label "$tag" 2>&1 | tail -n 2
    (cd "$work" && COMPOSE_PROJECT_NAME=labboard2-tour timeout 300 docker compose down -v >> "$root/.claude/tmp/tour_$tag.log" 2>&1)
    rm -rf "$work"
done
