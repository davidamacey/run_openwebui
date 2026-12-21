#!/bin/bash
# Install or update OpenCode the way its docs recommend: the official installer script, run from a file we can read
# (never piped into a shell), without touching shell startup files; the binary lands in ~/.opencode/bin and is linked
# into ~/.local/bin. Updates later are `opencode upgrade` (the CLI updates itself).
#   scripts/install_opencode.sh            install the latest release
#   scripts/install_opencode.sh 2.6.6      install a specific version
set -euo pipefail

version="${1:-}"
bin_dir="$HOME/.local/bin"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT

command -v curl > /dev/null || {
    echo "curl is required" >&2; exit 1
}
curl -fsSL --max-time 60 https://opencode.ai/v2/install -o "$tmp/install.sh"
echo "installer: $(wc -l < "$tmp/install.sh") lines, sha256 $(sha256sum "$tmp/install.sh" | cut -d' ' -f1)"
echo "reviewed 2026-12-20: downloads the platform package from the npm registry, installs to ~/.opencode/bin, no sudo"

if [[ -n "$version" ]]; then
    bash "$tmp/install.sh" --no-modify-path --version "$version"
else
    bash "$tmp/install.sh" --no-modify-path
fi

mkdir -p "$bin_dir"
ln -sfn "$HOME/.opencode/bin/opencode" "$bin_dir/opencode"
echo "opencode $("$bin_dir/opencode" --version)  ($bin_dir/opencode)"
