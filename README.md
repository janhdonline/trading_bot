# Agent-Native Modular Quant OS (v4.0.0 — Real-Data Quant Terminal)

Battle-tested, real-data **Crypto Quant & AI Decision Terminal** built for **Paper/Demo Mode only** and **Co-Pilot Human-in-the-Loop** execution.

## Quick Start
```bash
./scripts/start.sh
```
Open `http://127.0.0.1:8000` (user: `admin`, password in `.env`).

## Highlights (`v4.0.0`)
- **Zero-Key Real Live Market Feed (`connectors/exchanges/public_feed.py`):** Pulls live `4h/1h/15m` candles, real L2 orderbook depth (20 levels), true `aggTrades` Tick CVD from `data-api.binance.vision`, and live perpetual Funding/OI from `api.bybit.com` (no API key needed).
- **Real Multi-Month Walk-Forward & 500x Monte Carlo Stress Lab (`research/real_data_lab.py`, `plugins/backtest_engine/`):** Audits 1,500 real hourly bars per pair with zero lookahead, `0.06%/side` fees, `0.03%` slippage, TP1 50% + Breakeven partial exits, 500x Monte Carlo P95 Max Drawdown, and an interactive **Equity Curve (`AreaSeries`)** in Tab 5 (real unedited report saved in [reports/backtest_v4_real_data.md](reports/backtest_v4_real_data.md)).
- **Automated Paper Execution Broker (`intelligence/paper_broker.py`):** Monitors open demo positions against live prices for automatic **Stop-Loss**, **TP1 50% Partial + Breakeven SL shift**, **TP2 Exit**, persistent account equity tracking, and a **`-2.0%` Daily Drawdown Circuit Breaker** (auto `SOFT` Kill-Switch).
- **Two-Way Telegram Co-Pilot Bot (`connectors/social/telegram_sync.py`):** Interactive inline `✅ Approve` / `❌ Reject` dossier alerts plus `/status`, `/scan`, `/positions`, and `/kill` mobile commands.
- **GitHub Actions CI (`.github/workflows/ci.yml`):** Automated `ruff`, SHA-256 lock check, `bash -n`, and `pytest` on every push.

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
