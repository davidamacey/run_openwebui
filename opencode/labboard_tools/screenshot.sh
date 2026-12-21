#!/bin/bash
# Headless screenshot of a page (what it looks like, not just that it answers).
#   tools/screenshot.sh http://127.0.0.1:18101/ out.png [WxH]
set -euo pipefail
url="${1:?usage: screenshot.sh <url> <out.png> [WxH]}"
out="${2:?}"
size="${3:-1280x900}"
chrome="$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux*/chrome 2> /dev/null | sort | tail -n 1)" || chrome=""
# the Hearth Build sandbox has a system Chromium instead
[[ -x "$chrome" ]] || chrome="$(command -v chromium)" || chrome=""
[[ -x "$chrome" ]] || {
    echo "no headless Chromium found" >&2; exit 1
}
timeout 90 "$chrome" --headless=new --no-sandbox --disable-gpu --hide-scrollbars --virtual-time-budget=8000 \
    --window-size="${size/x/,}" --screenshot="$out" "$url" 2>&1 | tail -n 1
