#!/bin/bash
# Build the Hearth Open WebUI image from a git ref of our fork, without touching the clone's working tree.
#
#   scripts/hearth_webui_build.sh [<ref> [<image-tag>]]
#
# Defaults: HEARTH_WEBUI_REF (feat/media-gallery) and HEARTH_WEBUI_IMAGE (hearth-webui:v0.14.3-hearth.1).
# HEARTH_WEBUI_REPO overrides the clone path. The ref is exported with `git archive` and piped to `docker build -`
# (tarball context, https://docs.docker.com/build/concepts/context/#tarball-contexts). Needs Docker; it is
# not run by lane checks. Prints the image id.
set -euo pipefail

repo="${HEARTH_WEBUI_REPO:-/mnt/nvm/repos/open-webui}"
ref="${1:-${HEARTH_WEBUI_REF:-feat/media-gallery}}"
tag="${2:-${HEARTH_WEBUI_IMAGE:-hearth-webui:v0.14.3-hearth.1}}"

commit="$(git -C "$repo" rev-parse --verify --quiet "${ref}^{commit}")" || {
    echo "ref '$ref' not found in $repo" >&2
    exit 1
}

# A dirty checkout of the same commit means the image would not match what the owner sees on disk.
if [[ "$(git -C "$repo" rev-parse HEAD)" == "$commit" ]] \
    && [[ -n "$(git -C "$repo" status --porcelain --untracked-files=no)" ]]; then
    echo "refusing: $repo has uncommitted changes on $ref; commit or discard them first" >&2
    exit 1
fi

# The id compiled into the frontend: the last commit that touched what the frontend build reads (the COPY lines of
# the Dockerfile's `build` stage), so a backend-only change reuses the built frontend from the layer cache.
frontend="$(git -C "$repo" log -1 --format=%H "$commit" -- .gitignore .npmrc package.json package-lock.json \
    postcss.config.js svelte.config.js tailwind.config.js tsconfig.json vite.config.ts scripts crypto static src \
    backend/requirements-licenses.json)"
[[ -n "$frontend" ]] || frontend="$commit"

short="${commit:0:9}"
echo "building $tag from $ref ($short)"
# Source maps and the gzip size report only slow a home build down; the dev server has both.
git -C "$repo" archive --format=tar "$commit" \
    | docker build --build-arg "BUILD_HASH=$short" --build-arg "FRONTEND_BUILD_HASH=${frontend:0:9}" \
        --build-arg BUILD_SOURCEMAP=false --build-arg BUILD_COMPRESSED_SIZE=false \
        --build-arg USE_CUDA=false -t "$tag" -
docker image inspect --format '{{.Id}}' "$tag"
