#!/usr/bin/env bash
set -euo pipefail

if [ -f ".env" ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

HEALTH_URL="http://127.0.0.1:${DASHBOARD_PORT:-8000}/api/health"
if curl -fsS --max-time 5 "$HEALTH_URL" >/dev/null 2>&1; then
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) | Watchdog OK"
else
  echo "$(date -u +%Y-%m-%dT%H:%M:%SZ) | Health check failed; restarting quant-os"
  docker compose restart quant-os
fi
