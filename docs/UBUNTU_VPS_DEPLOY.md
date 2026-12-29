# ApexQuantLab v9.0 — 24/7 Ubuntu VPS Deployment Guide (`LIVE_SPOT` Ready)

Use this guide when moving from the **\$0/month Cloud Run `PAPER` sandbox** to a **24/7 dedicated Ubuntu VPS** for `BINANCE_TESTNET` and `LIVE_SPOT` trading.

## Why Ubuntu VPS for `LIVE_SPOT`?
1. **Fixed Static IPv4:** Required for Binance Spot API **Restrict access to trusted IPs only** (Cloud Run uses dynamic outbound IPs).
2. **Binance-Friendly Region:** Choose an EU location (Germany, Finland, Netherlands) to avoid `HTTP 451` geo-blocks (`region_ok: true`).
3. **Zero Idle Throttling:** Runs the live 10-pair WebSocket stream, 15-minute 5-Agent Pro Desk cycle, and 30-second Split-OCO reconciliation 24/7 for ~\$4–\$6/month (vs. ~\$30–\$50/month for Cloud Run `--min=1`).

---

## Step 1: Provision a Binance-Friendly Ubuntu VPS
Recommended providers (1–2 vCPU, 2 GB RAM, Ubuntu 24.04 LTS):
- **Hetzner Cloud:** Falkenstein (`fsn1`), Nuremberg (`nbg1`), or Helsinki (`hel1`) — ~€4.50/mo.
- **DigitalOcean / Vultr:** Frankfurt or Amsterdam — ~\$6/mo.

SSH into your server:
```bash
ssh root@YOUR_VPS_IP
```

---

## Step 2: Clone & Run the Automated Deploy Script
```bash
git clone https://github.com/janhdonline/trading_bot.git
cd trading_bot
chmod +x scripts/deploy_ubuntu_vps.sh

# Option A: With a custom domain (automatic Let's Encrypt HTTPS via Caddy)
./scripts/deploy_ubuntu_vps.sh --domain desk.yourdomain.com

# Option B: No domain (port 8000 bound to 127.0.0.1 only; access via SSH tunnel)
./scripts/deploy_ubuntu_vps.sh
```

What the script does automatically:
1. Prints your **VPS Static IPv4** and probes `https://api.binance.com/api/v3/time` (`HTTP 200` check).
2. Installs Docker + Compose plugin and configures UFW firewall (`22`, `80`, `443` only).
3. Generates a `chmod 600` `.env` file with:
   - Strong 28-char random `DASHBOARD_PASSWORD`
   - 6-digit random `LIVE_TRADE_PIN`
   - 64-hex `QUANT_MASTER_KEY` (for Fernet encryption)
   - `EXECUTION_MODE=PAPER` (safe default)
4. Builds & starts `apex-quant-lab-v9` with `restart: unless-stopped` and verifies `/api/health`.

> **Save the printed `DASHBOARD_PASSWORD`, `LIVE_TRADE_PIN`, and `VPS STATIC IP` immediately** in your password manager.

---

## Step 3: Verify Health & Region Probe
```bash
curl -sS http://127.0.0.1:8000/api/health
```
Confirm:
- `"status": "ok"`
- `"version": "9.0.0"`
- `"region_ok": true` and `"region_status": "OK"` (real `api.binance.com/api/v3/time` probe!)
- `"ws_connected": true`

---

## Step 4: Configure Telegram & Binance Spot API Keys
1. Open the dashboard (via `https://desk.yourdomain.com` or SSH tunnel `ssh -N -L 8000:127.0.0.1:8000 user@YOUR_VPS_IP` → `http://127.0.0.1:8000`).
2. Go to **Integrations & API**:
   - **Telegram:** Paste your `Bot Token` and your numeric `Chat ID`, click **Save Integrations**, then **Send Test Alert**. Test `/brief`, `/macro`, `/psych`, `/agents`, `/live_status`, and `/kill` in Telegram.
   - **Binance Spot API Key:** In Binance API Management:
     - Enable **Enable Reading** + **Enable Spot & Margin Trading** (Spot only).
     - **DISABLE** Withdrawals, Futures, and Internal Transfers.
     - Select **Restrict access to trusted IPs only** and enter your `VPS STATIC IP`.
     - Save the key & secret in **Integrations & API** (encrypted via Fernet) or in `.env`.

---

## Step 5: Safe Ramp-Up (`PAPER` → `BINANCE_TESTNET` → `LIVE_SPOT`)
1. **Stage 1 (`PAPER`):** Run in `PAPER` until **Walk-Forward & Lab → Live Spot Readiness Meter** passes 5/5 gates.
2. **Stage 2 (`BINANCE_TESTNET`):**
   - Create Spot Testnet keys at https://testnet.binance.vision
   - Edit `.env` (`EXECUTION_MODE=BINANCE_TESTNET`) and restart:
     ```bash
     docker compose up -d
     ```
   - Execute 1 small test Spot Long via **Live Spot Order (PIN)** and verify `SPLIT_2X_OCO` appears in **Live Spot Intents** and survives a `docker compose restart`.
3. **Stage 3 (`LIVE_SPOT`):**
   - Replace Testnet keys with your fixed-IP Live Binance Spot keys.
   - Set `EXECUTION_MODE=LIVE_SPOT` in `.env` and run `docker compose up -d`.
   - Start with minimum position size (`$25–$50 USDT`) to verify live OCO execution.

---

## Day-2 Operations
- **View live logs:** `docker compose logs -f --tail=100`
- **Update to latest git release:**
  ```bash
  git pull --ff-only && docker compose up -d --build
  ```
- **Database backup:** `cp shared_state/quant.db shared_state/quant_backup_$(date +%F).db`
- **Emergency stop:** Send `/kill` in Telegram or click **SOFT/HARD Kill-Switch** in the dashboard (cancels open live Binance orders immediately).
