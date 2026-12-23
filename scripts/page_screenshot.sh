#!/bin/bash
# Headless screenshot of a page with Playwright's Chromium (an HTTP 200 does not show what a page looks like).
#   scripts/page_screenshot.sh http://127.0.0.1:18101/ out.png [WxH]
set -euo pipefail
url="${1:?usage: page_screenshot.sh <url> <out.png> [WxH]}"
out="${2:?}"
size="${3:-1280x900}"
chrome="$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux*/chrome 2> /dev/null | sort | tail -n 1)"
[[ -x "$chrome" ]] || {
    echo "no Playwright chromium under ~/.cache/ms-playwright" >&2; exit 1
}
timeout 90 "$chrome" --headless=new --no-sandbox --disable-gpu --hide-scrollbars --virtual-time-budget=8000 \
    --window-size="${size/x/,}" --screenshot="$out" "$url" 2>&1 | tail -n 1
