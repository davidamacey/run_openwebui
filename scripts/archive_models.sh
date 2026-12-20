#!/bin/bash
# Download Hugging Face models listed in a manifest into the NAS model store.
#
#   scripts/archive_models.sh models/inkling-2-mini.manifest
#
# Manifest line:  name|repo|revision|dest|include1,include2   ('#' starts a comment;
# the include list is optional and means "whole repo" when empty).
# Each line is staged on local disk, copied to $NAS/<dest>/<revision>/, verified byte for
# byte, checksummed into $NAS/<dest>/<revision>.sha256, and then the staged copy is deleted.
# A line whose .sha256 already exists is skipped, so an interrupted run can be repeated.
#
# Env: NAS (default /mnt/nas/ai/models), STAGE (default <repo>/.claude/tmp/stage), HF (hf binary).
set -euo pipefail

manifest="${1:?usage: archive_models.sh <manifest>}"
repo_root="$(cd "$(dirname "$0")/.." && pwd)"
NAS="${NAS:-/mnt/nas/ai/models}"
STAGE="${STAGE:-$repo_root/.claude/tmp/stage}"
HF="${HF:-$(command -v hf || true)}"

[[ -f "$manifest" ]] || { echo "manifest not found: $manifest" >&2; exit 1; }
[[ -n "$HF" ]] || { echo "hf CLI not found (pip install -U huggingface_hub in a venv)" >&2; exit 1; }
for tool in rsync sha256sum xargs; do
  command -v "$tool" >/dev/null || { echo "$tool missing" >&2; exit 1; }
done
mkdir -p "$STAGE"

publish() { # name dest revision
  local name="$1" dest="$2" rev="$3" src dst bad
  src="$STAGE/$name/$rev"
  dst="$NAS/$dest/$rev"
  mkdir -p "$dst"
  rsync -a --exclude .cache "$src/" "$dst/"
  bad="$(rsync -rcn --itemize-changes --exclude .cache "$src/" "$dst/")"
  if [[ -n "$bad" ]]; then
    echo "VERIFY FAILED for $name, staged copy kept at $src:" >&2
    echo "$bad" >&2
    exit 1
  fi
  (cd "$dst" && find . -type f -print0 | sort -z | xargs -0 sha256sum) >"$NAS/$dest/$rev.sha256"
  rm -rf "${STAGE:?}/${name:?}"
}

while IFS='|' read -r name repo rev dest includes; do
  [[ -z "$name" || "$name" == \#* ]] && continue
  if [[ -f "$NAS/$dest/$rev.sha256" ]]; then
    echo "skip   $name (already in $dest/$rev)"
    continue
  fi
  args=()
  if [[ -n "$includes" ]]; then
    IFS=',' read -r -a patterns <<<"$includes"
    for p in "${patterns[@]}"; do args+=(--include "$p"); done
  fi
  echo "fetch  $name  $repo @ ${rev:0:12}  $(date -Is)"
  "$HF" download "$repo" --revision "$rev" --local-dir "$STAGE/$name/$rev" "${args[@]}"
  echo "copy   $name -> $dest/$rev"
  publish "$name" "$dest" "$rev"
done <"$manifest"
echo "done   $(date -Is)"
