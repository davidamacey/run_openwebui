#!/bin/bash
# Install what this project needs, inside the project folder. Extend it as the project grows.
set -euo pipefail
cd "$(dirname "$0")/.."

python_files="$(git ls-files -- '*requirements*.txt' 'pyproject.toml')"
if [[ -n "$python_files" ]]; then
    python3 -m venv .venv
    .venv/bin/pip install -q pytest
    while IFS= read -r file; do
        [[ "$file" != *requirements*.txt ]] || .venv/bin/pip install -q -r "$file"
    done <<< "$python_files"
    if [[ -f pyproject.toml ]] && grep -q '^\[project\]' pyproject.toml; then
        .venv/bin/pip install -q -e .
    fi
fi

while IFS= read -r manifest; do
    [[ -n "$manifest" ]] || continue
    dir="$(dirname "$manifest")"
    if [[ -f "$dir/package-lock.json" ]]; then
        (cd "$dir" && npm ci)
    else
        (cd "$dir" && npm install)
    fi
done <<< "$(git ls-files -- '*package.json')"
