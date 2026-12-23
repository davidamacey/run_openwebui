#!/bin/bash
# Every check of this project. Extend it as the project grows; never remove a check to get green.
set -euo pipefail
cd "$(dirname "$0")/.."

if [[ -f .pre-commit-config.yaml ]]; then
    command -v pre-commit > /dev/null || {
        echo "check: pre-commit is not installed, so the hooks cannot run" >&2
        exit 1
    }
    pre-commit run --all-files
fi

# `:(glob)**/` matches on the file name: the guards' own check_test_*.py scripts are not tests.
if [[ -n "$(git ls-files -- ':(glob)**/test_*.py' ':(glob)**/*_test.py')" ]]; then
    python=python3
    [[ ! -x .venv/bin/python ]] || python=.venv/bin/python
    "$python" -m pytest -v
fi

while IFS= read -r manifest; do
    [[ -n "$manifest" ]] || continue
    (
        cd "$(dirname "$manifest")"
        npm run check --if-present
        npm run build --if-present
        npm test --if-present
    )
done <<< "$(git ls-files -- '*package.json')"

echo "check: passed"
