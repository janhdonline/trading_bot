#!/usr/bin/env bash
set -euo pipefail

if [ -f ".env" ]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi

echo "=== Building & starting Agent-Native Modular Quant OS (v2.5) ==="
docker compose up -d --build

echo ""
echo "Dashboard is bound ONLY to 127.0.0.1:8000 for security."
echo "From your local machine or phone SSH client, create an SSH tunnel:"
echo "  ssh -N -L 8000:127.0.0.1:8000 <user>@<vps-ip>"
echo "Then open: http://127.0.0.1:8000"
