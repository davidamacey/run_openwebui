#!/bin/bash
# Print the HTML of a page after the app has run (client-side rendering finished).
#   tools/dump_dom.sh http://127.0.0.1:18101/projects/LAB | grep -o 'data-testid="[^"]*"' | sort | uniq -c
set -euo pipefail
url="${1:?usage: dump_dom.sh <url>}"
chrome="$(ls -d "$HOME"/.cache/ms-playwright/chromium-*/chrome-linux*/chrome 2> /dev/null | sort | tail -n 1)" || chrome=""
# the Hearth Build sandbox has a system Chromium instead
[[ -x "$chrome" ]] || chrome="$(command -v chromium)" || chrome=""
[[ -x "$chrome" ]] || {
    echo "no headless Chromium found" >&2; exit 1
}
timeout 90 "$chrome" --headless=new --no-sandbox --disable-gpu --virtual-time-budget=8000 --dump-dom "$url" 2> /dev/null
