# Agent-Native Modular Quant OS (v9.0.0 — Zero-Loophole Live Binance Spot & Autonomous Multi-Agent Trading Desk)

Institutional-grade, real-data **Crypto Quant & Autonomous 5-Agent Trading Desk** with **Paper/Demo Mode by default** (`EXECUTION_MODE=PAPER`) and an opt-in **Human-in-the-Loop Binance Spot Live Co-Pilot** (`BINANCE_TESTNET` / `LIVE_SPOT`) protected by constant-time PIN + 15m lockout, Basic Auth + CSRF, and 7 live fail-safes — designed to run at **\$0/month** on Google Cloud Run Starter Tier + Firestore Enterprise.

## Quick Start
```bash
./scripts/start.sh
```
Open `http://127.0.0.1:8000` (user: `admin`, password in `.env`).

## Highlights (`v9.0.0`)
- **5-Agent Autonomous Trading Desk (`agents/`):**
  - `MacroScoutBot` (DXY/QQQ/US10Y/Gold intermarket, ForexFactory high-impact USD news blackout, DeFiLlama stablecoin 7d flow + Fear & Greed), `ScannerBot` (10-pair MTF S+ ULTRA & ICT Killzone ranking), `RiskPsychGuardianBot` (Tilt Lock, 3/day cap, FOMO/spread/vol guard, drawdown throttle), `ChiefDeskAgent` (synthesizes a single strict `ProDecisionBrief` with 4-line brief, BST timestamp, and early invalidation), and `ExecutionCopilotBot` (15m autonomous desk loop, 7-day weekly audit, 5-gate Live Spot Readiness Meter).
- **Zero-Loophole Binance Spot Live Broker (`connectors/exchanges/binance_live_spot.py`, `connectors/exchanges/binance_spot_filters.py`):**
  - Strict `EXECUTION_MODE` (`PAPER` default, `BINANCE_TESTNET`, `LIVE_SPOT`), `LivePinGuard` (constant-time `hmac.compare_digest` + 5-attempt 15-minute lockout), Binance `PRICE_FILTER`/`LOT_SIZE`/`NOTIONAL`/`PERCENT_PRICE_BY_SIDE` precision rounding, server-time offset sync, region-block (`451`) detection, idempotent `clientOrderId` intent ledger (`live_order_intents` in SQLite + Firestore), Split-2× OCO (`50% TP1 + 50% TP2` with unified SL), startup intent recovery, and 30s position reconciliation.
- **v9.0 Pro Desk PWA UI & Strict Telegram Co-Pilot (`dashboard/ui/index.html`, `dashboard/ui/pro_desk_v9.js`, `connectors/social/telegram_sync.py`):**
  - Top-of-page **Pro Desk Card** (4-line brief, 5 agent heartbeat pills, BST timestamps, **Focus Mode** toggle, **Live Spot Order PIN modal**), **Lab Readiness Meter** (5 hard gates) & **7-Day Weekly Audit**, network-only `/sw.js` (`apex-quant-v9.0.0`) for `/api/live/` and `/api/pro-brief`, strict Telegram `chat_id` lock, and BST commands (`/brief`, `/macro`, `/psych`, `/agents`, `/weekly`, `/live_status`, `/kill`).
- **Inherited Institutional Core (`v8.0`):**
  - 4-TF (`1D/4H/1H/15M`) SMC Volume Profile & FVG, Armed Conditional Trigger Orders, 72h Cross-Pair Return Correlation Guard, Cloud-Persistent Fernet credentials, and SHA-256 locked `config/risk_limits.json`.

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and [design-system/apex-quant-lab/MASTER.md](design-system/apex-quant-lab/MASTER.md).
