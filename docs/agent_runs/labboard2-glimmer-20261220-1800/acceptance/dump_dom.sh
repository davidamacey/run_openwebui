#!/bin/bash
timeout 90 "/home/superdave/.cache/ms-playwright/chromium-1259/chrome-linux64/chrome" --headless=new --no-sandbox --disable-gpu --virtual-time-budget=8000 --dump-dom "$1" 2>/dev/null
