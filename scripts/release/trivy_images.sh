#!/bin/bash
# Run the vulnerability gate (trivy_gate.sh) on every image pinned in a compose file.
#
# usage: trivy_images.sh [trivy_gate.sh options] COMPOSE_FILE
# Every `image:` must carry a sha256 digest and nothing to fill in, or nothing is scanned: a skipped image
# must not look green. All images are scanned even after one fails.
# Exit: the worst of the scans: 0 clean, 1 findings, 2 unusable input.
set -euo pipefail

gate="$(dirname "${BASH_SOURCE[0]}")/trivy_gate.sh"
[[ $# -gt 0 && -f "${*: -1}" ]] || {
    echo "trivy_images: usage: trivy_images.sh [options] COMPOSE_FILE" >&2
    exit 2
}
compose="${*: -1}"
options=("${@:1:$#-1}")

mapfile -t images < <(sed -nE "s/^[[:space:]]+image:[[:space:]]*[\"']?([^\"'#]*[^\"'#[:space:]]).*/\1/p" "$compose")
[[ ${#images[@]} -gt 0 ]] || {
    echo "trivy_images: $compose names no image" >&2
    exit 2
}
for image in "${images[@]}"; do
    [[ "$image" =~ ^[^[:space:]$]+@sha256:[0-9a-f]{64}$ ]] || {
        echo "trivy_images: $compose: not pinned by digest: $image" >&2
        exit 2
    }
done

worst=0
for image in "${images[@]}"; do
    echo "== $image"
    status=0
    "$gate" "${options[@]}" image "$image" || status=$?
    ((status <= worst)) || worst=$status
done
exit "$worst"
