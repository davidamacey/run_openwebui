#!/bin/bash
# Put the local-only OpenCode config into a project folder.
#   scripts/opencode_project_init.sh /path/to/project [provider/model]
# Writes <project>/opencode.jsonc (never overwrites) and checks that OpenCode accepts it.
set -euo pipefail

target="${1:?usage: opencode_project_init.sh <project-dir> [provider/model]}"
model="${2:-}"
here="$(cd "$(dirname "$0")/.." && pwd)"

[[ -d "$target" ]] || {
    echo "not a directory: $target" >&2; exit 1
}
[[ ! -e "$target/opencode.jsonc" ]] || {
    echo "$target/opencode.jsonc exists; not overwriting" >&2; exit 1
}
command -v opencode > /dev/null || {
    echo "opencode not installed: run scripts/install_opencode.sh" >&2; exit 1
}

cp "$here/opencode/opencode.jsonc" "$target/opencode.jsonc"
if [[ -n "$model" ]]; then
    sed -i "s#^  \"model\": \"[^\"]*\"#  \"model\": \"$model\"#" "$target/opencode.jsonc"
fi
echo "wrote $target/opencode.jsonc (model: $(sed -n 's/^  "model": "\([^"]*\)".*/\1/p' "$target/opencode.jsonc"))"
(cd "$target" && opencode models 2>&1 | head -20) || true
