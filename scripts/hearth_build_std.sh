#!/bin/bash
# Export the owner's engineering kit (claude-setup) for the build sandbox into hearth/build/std/ (git-ignored), from which
# the image copies it to /opt/std. Only committed files at a pinned commit (`git archive`), only an allow list (no machine
# list, host notes or private skills), and the public-repo scan must pass. gitleaks runs in the image build.
#
#   scripts/hearth_build_std.sh          # HEARTH_KIT_REPO, HEARTH_KIT_REV, HEARTH_STD_OUT override the defaults
set -euo pipefail

root="$(cd "$(dirname "$0")/.." && pwd)"
kit="${HEARTH_KIT_REPO:-/mnt/nvm/repos/claude-setup}"
# The pinned kit commit: move it on purpose, then rebuild the image (scripts/hearth.sh build-sandbox build).
rev="${HEARTH_KIT_REV:-f88407bea9ccd706cd4ac741c4a0a4efa29ce90f}"
out="${HEARTH_STD_OUT:-$root/hearth/build/std}"

parts=(standards rules templates scripts/bootstrap_repo.py scripts/kit.py scripts/standards_drift.py)
skills=(codebase-audit docker-dev docs-vs-code env-audit migration-safety ratchet-guards repo-bootstrap smart-commit
    test-integrity-guards)
for skill in "${skills[@]}"; do
    parts+=("skills/$skill")
done

die() {
    echo "hearth_build_std: $*" >&2
    exit 1
}

[[ ! -e "$out" || -f "$out/KIT_REV" ]] || die "$out exists and is not an earlier export; not touching it"
git -C "$kit" cat-file -e "$rev^{commit}" 2> /dev/null || die "commit $rev is not in $kit"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
std="$work/std"
mkdir -p "$std/tools"
git -C "$kit" archive --format=tar "$rev" -- "${parts[@]}" > "$work/kit.tar"
tar -xf "$work/kit.tar" -C "$std"
# Its steps are `gh` issue filing, which the sandbox cannot do.
rm -f "$std/skills/codebase-audit/references/bug-triage.md"
cp "$root"/opencode/labboard_tools/*.sh "$std/tools/"
echo "$rev" > "$std/KIT_REV"

(cd "$std" && find . -type f -print0 | sort -z | xargs -0 python3 -B "$root/scripts/hooks/public_repo_scan.py") \
    || die "the kit has private details (listed above); nothing was exported"

chmod -R u+w,go+rX "$std"
[[ ! -d "$out" ]] || rm -rf "$out"
mkdir -p "$(dirname "$out")"
mv "$std" "$out"
echo "hearth_build_std: exported $(git -C "$kit" log -1 --format='%h %cs' "$rev") to $out"
