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

short="${commit:0:9}"
echo "building $tag from $ref ($short)"
git -C "$repo" archive --format=tar "$commit" \
    | docker build --build-arg "BUILD_HASH=$short" --build-arg USE_CUDA=false -t "$tag" -
docker image inspect --format '{{.Id}}' "$tag"
