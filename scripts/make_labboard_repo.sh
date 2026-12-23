#!/bin/bash
# Create the empty LabBoard v2 repo for one model: the agent instructions, the product spec, a copy of the engineering standards, the screenshot tools,
# the local-only OpenCode config with the chosen model, one commit and a tag `base`.
#   scripts/make_labboard_repo.sh glimmer glimmer-gptq/muse-glimmer-gptq     -> /mnt/nvm/repos/labboard2-glimmer
# LABBOARD_ROOT changes the parent folder. Web search is off in the bake-off copy of the config (docs/BAKEOFF.md).
set -euo pipefail

tag="${1:?usage: make_labboard_repo.sh <tag> <provider/model>}"
model="${2:?}"
here="$(cd "$(dirname "$0")/.." && pwd)"
repo="${LABBOARD_ROOT:-/mnt/nvm/repos}/labboard2-$tag"
rules="/mnt/nvm/repos/claude-setup/rules"

[[ ! -e "$repo" ]] || {
    echo "$repo exists" >&2; exit 1
}
mkdir -p "$repo/docs/standards" "$repo/tools"
git -C "$repo" init -q -b main
cp "$here/docs/design/labboard2_AGENTS.md" "$repo/AGENTS.md"
cp "$here/docs/design/labboard2_SPEC.md" "$repo/SPEC.md"
for f in python api database svelte docker shell security; do cp "$rules/$f.md" "$repo/docs/standards/$f.md"; done
cp "$here"/opencode/labboard_tools/*.sh "$repo/tools/"
cp "$here/opencode/opencode.jsonc" "$repo/opencode.jsonc"
sed -i "s#^  \"model\": \"[^\"]*\"#  \"model\": \"$model\"#" "$repo/opencode.jsonc"
# Every model gets the same information: no web search, unlike daily use of the config.
sed -i -e 's#^  "websearch": .*,$#  "websearch": false,#' -e '/"websearch.use", "resource": "exa"/d' "$repo/opencode.jsonc"
printf '.claude/\n.opencode/\nnode_modules/\n__pycache__/\n.venv/\n.env\n*.pyc\n' > "$repo/.gitignore"
git -C "$repo" add -A
git -C "$repo" commit -q -m "chore: start LabBoard v2 with spec, standards, tools and local OpenCode config"
git -C "$repo" tag base
echo "$repo ready ($model), $(git -C "$repo" ls-files | wc -l) files, tag base"
