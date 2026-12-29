#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
# ApexQuantLab v9.0 — 24/7 Ubuntu VPS Zero-Loophole Deployment Script
# Tested on: Ubuntu 22.04 / 24.04 LTS (Hetzner EU / DigitalOcean EU / Vultr)
# Usage:
#   ./scripts/deploy_ubuntu_vps.sh [--domain desk.yourdomain.com] [--force-env]
# ==============================================================================

DOMAIN=""
FORCE_ENV=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --domain)
      DOMAIN="${2:-}"
      shift 2
      ;;
    --force-env)
      FORCE_ENV=1
      shift
      ;;
    *)
      echo "Unknown option: $1"
      echo "Usage: $0 [--domain desk.yourdomain.com] [--force-env]"
      exit 1
      ;;
  esac
done

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
cd "${REPO_DIR}"

echo "=== [1/6] Checking VPS Static IP & Binance Spot Region Compatibility ==="
VPS_IP="$(curl -4s --max-time 8 https://ifconfig.me || echo 'UNKNOWN')"
echo "VPS Outbound IPv4 (for Binance Fixed IP Whitelist): ${VPS_IP}"

BN_HTTP="$(curl -sS -o /dev/null -w '%{http_code}' --max-time 8 https://api.binance.com/api/v3/time || echo '000')"
if [[ "${BN_HTTP}" == "200" ]]; then
  echo "Binance Spot Region Check: PASS (HTTP 200 from https://api.binance.com/api/v3/time)"
elif [[ "${BN_HTTP}" == "451" ]]; then
  echo "WARNING: Binance returned HTTP 451 (GEO-BLOCKED). Move VPS to EU (Germany/Finland/Netherlands) before enabling LIVE_SPOT!"
else
  echo "WARNING: Binance probe returned HTTP ${BN_HTTP}. Verify outbound HTTPS connectivity."
fi

echo "=== [2/6] Installing Docker, Compose Plugin & UFW (if missing) ==="
if ! command -v docker >/dev/null 2>&1; then
  sudo apt-get update -y
  sudo apt-get install -y ca-certificates curl gnupg ufw openssl
  curl -fsSL https://get.docker.com | sudo sh
  sudo usermod -aG docker "${USER}" || true
fi

if ! docker compose version >/dev/null 2>&1; then
  sudo apt-get update -y
  sudo apt-get install -y docker-compose-plugin
fi

echo "=== [3/6] Configuring UFW Firewall (22/tcp, 80/tcp, 443/tcp only) ==="
if command -v ufw >/dev/null 2>&1; then
  sudo ufw allow OpenSSH >/dev/null 2>&1 || true
  sudo ufw allow 80/tcp >/dev/null 2>&1 || true
  sudo ufw allow 443/tcp >/dev/null 2>&1 || true
  sudo ufw --force enable >/dev/null 2>&1 || true
fi

echo "=== [4/6] Generating Hardened .env (chmod 600) ==="
mkdir -p shared_state logs
if [[ ! -f .env || "${FORCE_ENV}" -eq 1 ]]; then
  STRONG_PASS="$(openssl rand -base64 24 | tr -dc 'A-Za-z0-9' | head -c 28)"
  MASTER_KEY="$(openssl rand -hex 32)"
  LIVE_PIN="$(python3 -c 'import secrets; print(f"{secrets.randbelow(900000) + 100000}")')"

  cat > .env <<EOF
# ApexQuantLab v9.0 — Ubuntu VPS Production Environment (Generated $(date -u +%Y-%m-%dT%H:%M:%SZ))
DASHBOARD_USERNAME=admin
DASHBOARD_PASSWORD=${STRONG_PASS}
QUANT_MASTER_KEY=${MASTER_KEY}

# Safe Default: Start in PAPER -> test BINANCE_TESTNET -> switch to LIVE_SPOT only after 5/5 Readiness Gates
EXECUTION_MODE=PAPER

# Constant-time PIN required for POST /api/live/execute (5 wrong attempts = 15m lockout)
LIVE_TRADE_PIN=${LIVE_PIN}

# Optional: Binance Spot API credentials (Spot Trading ONLY, Withdrawals DISABLED, Fixed IP=${VPS_IP})
# You can also save these encrypted via the Dashboard Integrations & API tab.
BINANCE_API_KEY=
BINANCE_API_SECRET=

# Background 15m Pro Desk + 30s Live OCO Reconciliation
QUANT_ENABLE_BG_SYNC=1
QUANT_ENABLE_PRO_DESK=1
EOF
  chmod 600 .env
  echo "Created hardened .env (chmod 600)."
  echo "------------------------------------------------------------------"
  echo "SAVE THESE CREDENTIALS IN YOUR PASSWORD MANAGER (SHOWN ONCE):"
  echo "  DASHBOARD_USERNAME : admin"
  echo "  DASHBOARD_PASSWORD : ${STRONG_PASS}"
  echo "  LIVE_TRADE_PIN     : ${LIVE_PIN}"
  echo "  VPS STATIC IP      : ${VPS_IP}"
  echo "------------------------------------------------------------------"
else
  chmod 600 .env
  echo "Existing .env preserved (use --force-env to regenerate)."
fi

echo "=== [5/6] Building & Starting 24/7 Docker Container ==="
docker compose up -d --build

echo "Waiting for /api/health on 127.0.0.1:8000..."
for i in $(seq 1 20); do
  if HEALTH="$(curl -fsS --max-time 4 http://127.0.0.1:8000/api/health 2>/dev/null)"; then
    echo "LIVE HEALTH: ${HEALTH}"
    break
  fi
  sleep 2
done

if [[ -n "${DOMAIN}" ]]; then
  echo "=== [6/6] Configuring Caddy Automatic HTTPS for ${DOMAIN} ==="
  if ! command -v caddy >/dev/null 2>&1; then
    sudo apt-get update -y
    sudo apt-get install -y debian-keyring debian-archive-keyring apt-transport-https curl
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
    curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list >/dev/null
    sudo apt-get update -y
    sudo apt-get install -y caddy
  fi
  sudo tee /etc/caddy/Caddyfile >/dev/null <<EOF
${DOMAIN} {
    encode gzip
    reverse_proxy 127.0.0.1:8000 {
        flush_interval -1
    }
}
EOF
  sudo systemctl reload caddy || sudo systemctl restart caddy
  echo "HTTPS Active: https://${DOMAIN}"
else
  echo "=== [6/6] Localhost-Only Mode (No --domain provided) ==="
  echo "Port 8000 is bound strictly to 127.0.0.1. Access securely via SSH tunnel:"
  echo "  ssh -N -L 8000:127.0.0.1:8000 ${USER}@${VPS_IP}"
  echo "Then open http://127.0.0.1:8000 in your local browser, or re-run with --domain desk.yourdomain.com for HTTPS."
fi

echo "=== Deployment Complete ==="
