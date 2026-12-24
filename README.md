# Agent-Native Modular Quant OS (v3.2.0 — Pro Trading Terminal)

Institutional-grade, modular **Crypto Quant & AI Decision Terminal** built for **Paper/Demo Mode only** and **Co-Pilot Human-in-the-Loop** execution.

## Quick Start
```bash
./scripts/start.sh
```
Open `http://127.0.0.1:8000` (user: `admin`, password in `.env`).

## Highlights (`v3.2.0`)
- **5-Pair Live Opportunity Scanner (`POST /api/scan-all`):** Scans `BTC/USDT`, `ETH/USDT`, `SOL/USDT`, `BNB/USDT`, and `XRP/USDT` concurrently across all 6 uncorrelated plugins and ranks pairs by Confluence Score & MTF alignment.
- **TradingView Lightweight Charts v5 Pro Suite:** Full-width `fitContent()` candles, **`4H | 1H | 15M`** timeframe switcher, **`EMA 20` / `EMA 50` / `VWAP` / `Volume`** overlays, Entry/SL/TP1 price lines, and a visual **L2 Orderbook Depth Bar** (`Bid %` vs `Ask %` + CVD Delta).
- **Actionable 6-Layer Co-Pilot Dossier:** Circular Confluence Gauge (`0–100`), **"What's Missing for A+?"** checklist, **Interactive Risk Calculator** (`0.50%–1.00%` slider with live Max Loss, TP1 Profit, and visual R:R bar), and per-plugin **Signal Inspector**.
- **Active Demo Positions & Live Portfolio Heat (`2.50%` Cap):** Tracks open paper trades in SQLite WAL (`demo_positions`) with live Unrealized PnL (`$` & `%`), enforces the `2.50%` Portfolio Heat cap via `core/risk_engine.py`, and provides 1-click Close.
- **Walk-Forward Out-of-Sample Backtest & Brier Calibration:** Zero-lookahead bar-by-bar SL/TP simulation (`0.06%/side` fees + `0.03%` slippage) + Shadow Tracker (`+1h/+6h/+24h`) and Loss Autopsy.

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
