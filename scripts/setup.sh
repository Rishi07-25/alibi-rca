#!/usr/bin/env sh
# One-command setup without Docker. Needs Python 3.11+. Uses uv if present, else venv + pip.
set -eu
cd "$(dirname "$0")/.."
if command -v uv >/dev/null 2>&1; then
  uv venv -q --python 3.12 .venv 2>/dev/null || uv venv -q .venv
  uv pip install -q -p .venv -c requirements.lock -e '.[dev]'
else
  PY=${PYTHON:-python3}
  "$PY" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else "Python 3.11+ required")'
  "$PY" -m venv .venv
  .venv/bin/pip install -q --upgrade pip
  .venv/bin/pip install -q -c requirements.lock -e '.[dev]'
fi
.venv/bin/alibi generate --set examples --out examples
.venv/bin/pytest -q
echo "Ready. Try: .venv/bin/alibi demo   (optional dashboard: .venv/bin/alibi ui)"
