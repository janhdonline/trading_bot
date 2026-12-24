# Agent-Native Modular Quant OS (v5.0.0 — Bidirectional Real-Data Quant Terminal)

Institutional-grade, real-data **Crypto Quant & AI Decision Terminal** built strictly for **Paper/Demo Mode** and **Co-Pilot Human-in-the-Loop** execution.

## Quick Start
```bash
./scripts/start.sh
```
Open `http://127.0.0.1:8000` (user: `admin`, password in `.env`).

## Highlights (`v5.0.0`)
- **Bidirectional Regime-Adaptive Alpha Engine (`LONG` + `SHORT`):** `ConfluenceGate`, `AICouncil`, `MarketStructurePlugin`, `MacroRegimePlugin`, and `BacktestEngine` all adapt across bull (`A+ BUY ZONE`), bear (`A+ SHORT ZONE`), and chop (`WAIT`) regimes using `EMA200` macro trend gating and `1.8×ATR(14)` stop floors.
- **Zero-Key Real-Time WebSocket + Public Market Feed (`connectors/exchanges/ws_stream.py`, `public_feed.py`):** Sub-second live ticks from `wss://data-stream.binance.vision`, `4h/1h/15m` candles, 20-level L2 orderbook depth, true `aggTrades` Tick CVD, and Bybit V5 perpetual funding/OI.
- **6-Month Multi-Regime Walk-Forward & 500× Monte Carlo Audit (`research/real_data_lab.py`):** Audits **4,300 real hourly bars per pair** (21,500 candles across BTC/ETH/SOL/BNB/XRP) with `0.06%/side` taker fees, `0.03%` slippage, `TP1 2.0R` 50% + Breakeven, `1.5×ATR14` trailing runners, and Long vs Short per-regime breakdown ([reports/backtest_v5_bidirectional.md](reports/backtest_v5_bidirectional.md)).
- **Correlation Risk Guard & Bidirectional PaperBroker (`core/risk_engine.py`, `intelligence/paper_broker.py`):** Enforces `0.5%–1.0%` per-trade risk, `2.5%` total portfolio heat, `2.0%` same-direction correlation cap + duplicate-symbol guard (`VETO_CORRELATED_EXPOSURE`), crowded-long/crowded-short funding vetoes, `-2.0%` daily drawdown auto-`SOFT` Kill-Switch, and automatic LONG/SHORT SL, TP1 partial + Breakeven, ATR trailing, and TP2 exits.
- **Mobile-Native Terminal + Telegram Long-Polling Bot (`dashboard/ui/index.html`, `connectors/social/telegram_sync.py`):** Fixed mobile bottom navigation bar (`< 640px`), 1-click Demo `LONG`/`SHORT` execution, plus two-way Telegram `getUpdates` long-polling (no public webhook domain required).
- **Cloud Run & Docker Ready (`Dockerfile`, `.github/workflows/ci.yml`):** Honors `${PORT:-8000}`, persists SQLite WAL state, logs structured JSONL decision audits, and runs automated CI checks on every push.

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
