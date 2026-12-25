# Agent-Native Modular Quant OS (v6.0.0 — Sniper Precision Decision Engine & Cloud Memory)

Institutional-grade, real-data **Crypto Quant & AI Decision Terminal** built strictly for **Paper/Demo Mode** and **Co-Pilot Human-in-the-Loop** execution.

## Quick Start
```bash
./scripts/start.sh
```
Open `http://127.0.0.1:8000` (user: `admin`, password in `.env`).

## Highlights (`v6.0.0`)
- **Sniper Liquidity-Sweep Pullback Engine (`plugins/ta_indicators/adapter.py`, `plugins/backtest_engine/adapter.py`):** Empirically validated across **21,500 real Binance hourly candles** (4,300 bars/pair × 5 pairs, `0.06%/side` fee + `0.03%` slippage). Profitable on **all 5/5 major pairs** (`BTC PF 1.91 / 63.2% WR`, `BNB PF 2.14 / 64.3% WR`, `XRP PF 1.39`, `SOL PF 1.34`, `ETH PF 1.12`, MC P95 DD `-4.3%` to `-7.3%`). See [reports/backtest_v6_sniper.md](reports/backtest_v6_sniper.md).
- **Zero-Key Bybit V5 Smart Money & BTC Macro-Leader Guard (`connectors/exchanges/public_feed.py`, `intelligence/confluence_gate.py`):** Streams live 1h Open Interest Delta (`/v5/market/open-interest`) and Retail Long/Short Crowding Ratio (`/v5/market/account-ratio`), penalizes `>= 70%` crowded retail longs, blocks counter-BTC altcoin trades, and flags `> 2.0×ATR` FOMO chasing.
- **Mobile-First Sniper Precision Card (`dashboard/ui/index.html`):** Displays Setup Grade (`S-TIER`, `A+`, `WATCHLIST`, `NO_TRADE`), Empirical 6M Real Sniper Edge badge, Exact Action Plan / Trigger Price, 6-Point Pre-Trade Confirmation Shield, 1-Tap Copy Trade Ticket, and Walk-Forward strategy switcher (`Sniper Sweep v6.0` vs `Trend Momentum v5.0`) with zero horizontal overflow at `390×844`.
- **Permanent Cloud Memory via Free Starter Tier Firestore (`core/firestore_sync.py`, `firestore.rules`):** Zero-extra-dependency Firestore Enterprise REST sync via Cloud Run IAM metadata token mirrors `system_state` (Kill-Switch), `demo_positions`, and `trade_journal` so state survives Cloud Run cold starts. Secured by server-only `firestore.rules` (audited `5/5`).
- **Correlation Risk Guard & Bidirectional PaperBroker (`core/risk_engine.py`, `intelligence/paper_broker.py`):** Enforces `0.5%–1.0%` per-trade risk, `2.5%` total portfolio heat, `2.0%` same-direction correlation cap + duplicate-symbol guard (`VETO_CORRELATED_EXPOSURE`), and `-2.0%` daily drawdown auto-`SOFT` Kill-Switch.

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
