#!/bin/bash
# Bundle every build project to the NAS (run nightly by systemd/hearth-build-backup.timer, by hand any time).
#
#   scripts/hearth_build_backup.sh      # HEARTH_BUILD_PROJECTS, HEARTH_BUILD_BACKUPS, HEARTH_DATA override the defaults
#
# Restore: git clone <backups>/<project>/<date>.bundle <folder>. The agent writes these repos, so nothing in them is run
# on the host (no hooks, no fsmonitor) and nothing that points outside the projects folder is followed.
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
keep=14

# Only the two settings this needs are read from .env; the file is never sourced.
setting() {
    local value="${!1:-}"
    if [[ -z "$value" && -f "$root/.env" ]]; then
        value="$(sed -n "s/^$1=//p" "$root/.env" | tail -n 1)"
    fi
    echo "${value:-$2}"
}

projects="$(setting HEARTH_BUILD_PROJECTS /mnt/nvm/repos/hearth-projects)"
data="$(setting HEARTH_DATA /mnt/nas/apps/hearth)"
backups="${HEARTH_BUILD_BACKUPS:-$data/build-backups}"

safe_git() {
    git -c core.hooksPath=/dev/null -c core.fsmonitor=false "$@"
}

bundle() {
    local repo="$1" dest="$2" out partial old
    mkdir -p "$dest"
    out="$dest/$(date +%F).bundle"
    partial="$out.partial"
    if ! { safe_git -C "$repo" bundle create --quiet "$partial" --all && safe_git -C "$repo" bundle verify --quiet "$partial" 2> /dev/null; }; then
        rm -f "$partial"
        return 1
    fi
    mv "$partial" "$out"
    # Names are dates, so the sorted order is the age.
    for old in $(find "$dest" -maxdepth 1 -name '*.bundle' -printf '%f\n' | sort -r | tail -n +$((keep + 1))); do
        rm -f "${dest:?}/$old"
    done
}

failed=0
for dir in "$projects"/*; do
    [[ -d "$dir" && ! -L "$dir" && -d "$dir/.git" && ! -L "$dir/.git" ]] || continue
    # A repo without a commit has nothing to bundle; one that cannot be read or bundled is reported.
    if refs="$(safe_git -C "$dir" for-each-ref --count=1 --format='%(refname)')"; then
        [[ -n "$refs" ]] || continue
        if bundle "$dir" "$backups/${dir##*/}"; then continue; fi
    fi
    echo "hearth_build_backup: could not bundle ${dir##*/}" >&2
    failed=1
done
exit "$failed"
