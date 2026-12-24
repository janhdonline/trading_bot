#!/usr/bin/env bash
set -euo pipefail

PY_BIN="${PY_BIN:-.venv/bin/python}"
UVICORN_BIN="${UVICORN_BIN:-.venv/bin/uvicorn}"

if [ ! -x "$PY_BIN" ]; then
  PY_BIN="$(command -v python3)"
fi
if [ ! -x "$UVICORN_BIN" ]; then
  UVICORN_BIN="$(command -v uvicorn)"
fi

if [ ! -f ".env" ]; then
  echo "Generating .env with secure SETTINGS_MASTER_KEY and DASHBOARD_PASSWORD..."
  "$PY_BIN" - <<'EOF'
import pathlib, secrets
from cryptography.fernet import Fernet
key = Fernet.generate_key().decode()
pwd = secrets.token_urlsafe(18)
pathlib.Path(".env").write_text(
    f"SETTINGS_MASTER_KEY={key}\n"
    f"DASHBOARD_PASSWORD={pwd}\n"
    "DASHBOARD_HOST=127.0.0.1\n"
    "DASHBOARD_PORT=8000\n"
    "QUANT_DB_PATH=./shared_state/quant.db\n"
    "QUANT_ENV=demo\n"
    "QUANT_ENABLE_BG_SYNC=1\n",
    encoding="utf-8",
)
print("Created .env (read DASHBOARD_PASSWORD from .env to sign in as user 'admin').")
EOF
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

export QUANT_ENABLE_BG_SYNC="${QUANT_ENABLE_BG_SYNC:-1}"
HOST="${DASHBOARD_HOST:-127.0.0.1}"
PORT="${DASHBOARD_PORT:-8000}"

echo "Starting ApexQuantLab v3.1 on http://${HOST}:${PORT} (DEMO ONLY)..."
exec "$UVICORN_BIN" dashboard.api.app:app --host "$HOST" --port "$PORT"
