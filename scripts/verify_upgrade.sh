#!/usr/bin/env bash
set -euo pipefail

if [ -f ".env" ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

PY_BIN="${PY_BIN:-.venv/bin/python}"
RUFF_BIN="${RUFF_BIN:-.venv/bin/ruff}"
PYTEST_BIN="${PYTEST_BIN:-.venv/bin/pytest}"

if [ ! -x "$PY_BIN" ]; then
  PY_BIN="$(command -v python3)"
fi
if [ ! -x "$RUFF_BIN" ]; then
  RUFF_BIN="$(command -v ruff)"
fi
if [ ! -x "$PYTEST_BIN" ]; then
  PYTEST_BIN="$(command -v pytest)"
fi

echo "=== [verify_upgrade] 1/3 Ruff Lint ==="
"$RUFF_BIN" check .

echo "=== [verify_upgrade] 2/3 Risk Limits SHA-256 Check ==="
sha256sum -c config/risk_limits.sha256

echo "=== [verify_upgrade] 3/3 Pytest Suite ==="
"$PYTEST_BIN" -q "$@"

echo "=== [verify_upgrade] ALL CHECKS PASSED ==="
