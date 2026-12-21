#!/bin/bash
# Does our Open WebUI branch still rebase onto a newer upstream tag? Reports the conflicted files and cleans up.
#
#   scripts/hearth_fork_check.sh v0.15.0
#
# Works in a throwaway worktree and branch inside the clone (HEARTH_WEBUI_REPO, default /mnt/nvm/repos/open-webui);
# the branch HEARTH_WEBUI_REF (default feat/media-gallery) is only read. HEARTH_FORK_BASE is the tag it was cut from.
set -euo pipefail

new_tag="${1:?usage: hearth_fork_check.sh <new-upstream-tag>}"
repo="${HEARTH_WEBUI_REPO:-/mnt/nvm/repos/open-webui}"
ref="${HEARTH_WEBUI_REF:-feat/media-gallery}"
base="${HEARTH_FORK_BASE:-v0.14.3}"
work="$repo/.claude/worktrees/rebase-check"
branch="hearth-rebase-check"

cleanup() {
    git -C "$work" rebase --abort > /dev/null 2>&1 || true
    git -C "$repo" worktree remove --force "$work" > /dev/null 2>&1 || true
    git -C "$repo" branch -D "$branch" > /dev/null 2>&1 || true
}
trap cleanup EXIT

if [[ -e "$work" ]]; then
    echo "$work already exists; remove it first (git -C $repo worktree remove --force $work)" >&2
    exit 1
fi

git -C "$repo" fetch --tags origin
git -C "$repo" rev-parse --verify --quiet "refs/tags/$new_tag" > /dev/null || {
    echo "tag $new_tag not found after fetch" >&2
    exit 1
}
git -C "$repo" worktree add -b "$branch" "$work" "$ref"

if git -C "$work" rebase --onto "$new_tag" "$base"; then
    count="$(git -C "$work" rev-list --count "$new_tag..HEAD")"
    echo "CLEAN: $ref rebases onto $new_tag ($count commits)"
else
    echo "CONFLICTS rebasing $ref onto $new_tag in:"
    git -C "$work" diff --name-only --diff-filter=U
    exit 2
fi
