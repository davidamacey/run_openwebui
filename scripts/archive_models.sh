#!/bin/bash
# Download Hugging Face models listed in a manifest straight into the NAS model store.
#
#   scripts/archive_models.sh models/inkling-2-mini.manifest
#
# Manifest line:  name|repo|revision|dest|file1,file2   ('#' starts a comment; the file list is
# optional, exact file names, and means "whole repo" when empty).
# Files land in $NAS/<dest>/<revision>/ with nothing staged on local disk. Only files that are
# missing or the wrong size are fetched, so an interrupted run can be repeated. Every file is then
# hashed and compared with the sha256 Hugging Face publishes for it; a mismatch stops the run.
# All checksums of the folder go to $NAS/<dest>/<revision>.sha256.
# hf leaves a small .cache/ metadata folder inside each revision folder; it is excluded from checksums.
#
# Env: NAS (default /mnt/nas/ai/models), HF (hf binary, default found on PATH). Gated repos need `hf auth login` first.
set -euo pipefail

manifest="${1:?usage: archive_models.sh <manifest>}"
NAS="${NAS:-/mnt/nas/ai/models}"
HF="${HF:-$(command -v hf || true)}"

[[ -f "$manifest" ]] || {
    echo "manifest not found: $manifest" >&2; exit 1
}
[[ -n "$HF" ]] || {
    echo "hf CLI not found (pip install -U huggingface_hub in a venv)" >&2; exit 1
}
for tool in curl jq sha256sum xargs; do
    command -v "$tool" > /dev/null || {
        echo "$tool missing" >&2; exit 1
    }
done

while IFS='|' read -r name repo rev dest files; do
    [[ -z "$name" || "$name" == \#* ]] && continue
    dst="$NAS/$dest/$rev"
    mkdir -p "$dst"

    # The listing goes through huggingface_hub so the saved login is used: gated repos hide the checksums from anonymous callers.
    tree="$(/usr/bin/python3 -B "$(dirname "$0")/hf_tree.py" "$repo" "$rev" 2> /dev/null)" \
        || tree="$(curl -sf --max-time 60 "https://huggingface.co/api/models/$repo/tree/$rev?recursive=true")" \
        || {
            echo "cannot list $repo @ $rev" >&2; exit 1
        }
    patterns=()
    [[ -n "$files" ]] && IFS=',' read -r -a patterns <<< "$files"

    # Wanted files as "path<TAB>size<TAB>sha256" (sha256 is empty for non-LFS files).
    wanted=()
    missing=()
    while IFS=$'\t' read -r path size oid; do
        if ((${#patterns[@]})); then
            hit=0
            for p in "${patterns[@]}"; do [[ "$path" == "$p" ]] && hit=1; done
            ((hit)) || continue
        fi
        wanted+=("$path"$'\t'"$size"$'\t'"$oid")
        if [[ ! -f "$dst/$path" || "$(stat -c %s "$dst/$path")" != "$size" ]]; then
            missing+=("$path")
        fi
    done < <(jq -r '.[] | select(.type=="file") | [.path, .size, (.lfs.oid // "")] | @tsv' <<< "$tree")

    if ((${#wanted[@]} == 0)); then
        echo "no files matched for $name ($repo)" >&2
        exit 1
    fi

    if ((${#missing[@]})); then
        echo "fetch  $name  $repo @ ${rev:0:12}  ${#missing[@]}/${#wanted[@]} files  $(date -Is)"
        "$HF" download "$repo" "${missing[@]}" --revision "$rev" --local-dir "$dst"
    else
        echo "have   $name (${#wanted[@]} files already in $dest/$rev)"
    fi

    echo "hash   $name"
    sumfile="$NAS/$dest/$rev.sha256"
    (cd "$dst" && find . -path ./.cache -prune -o -type f -print0 | sort -z | xargs -0 sha256sum) > "$sumfile.tmp"
    for row in "${wanted[@]}"; do
        IFS=$'\t' read -r path size oid <<< "$row"
        [[ -z "$oid" ]] && continue
        got="$(awk -v p="./$path" '$2 == p { print $1 }' "$sumfile.tmp")"
        if [[ "$got" != "$oid" ]]; then
            echo "CHECKSUM MISMATCH $path in $dst (expected $oid, got ${got:-missing})" >&2
            rm -f "$sumfile.tmp"
            exit 1
        fi
    done
    mv "$sumfile.tmp" "$sumfile"
    echo "ok     $name  verified against Hugging Face sha256"
done < "$manifest"
echo "done   $(date -Is)"
