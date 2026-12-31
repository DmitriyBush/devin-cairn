#!/usr/bin/env bash
# cairn browser client launcher (bash).
# Usage: ./browser.sh <command> [args]   (same commands as browser.py)
set -e
DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="${DEVIN_PYTHON:-python3}"
command -v "$PY" >/dev/null 2>&1 || PY=python
exec "$PY" "$DIR/browser.py" "$@"
