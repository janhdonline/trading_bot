# Agent-Native Modular Quant OS (v7.2.0 — Real-Time 3-Tier Live Charts, TradingView Parity & Google AI Pro)

Institutional-grade, real-data **Crypto Quant & AI Decision Terminal** built strictly for **Paper/Demo Mode** and **Co-Pilot Human-in-the-Loop** execution — designed to run at **\$0/month** with your existing **Google AI Pro** account and **zero paid third-party APIs**.

## Quick Start
```bash
./scripts/start.sh
```
Open `http://127.0.0.1:8000` (user: `admin`, password in `.env`).

## Highlights (`v7.2.0`)
- **100% Real-Time 3-Tier Exchange Feeds & Chart-to-Engine Parity (`core/indicators.py`, `connectors/exchanges/public_feed.py`, `connectors/exchanges/ws_stream.py`, `dashboard/api/sync_worker.py`):**
  - Fetches **250 real candles** across `5m / 15m / 1h / 4h / 1d` via parallel `asyncio.gather` — fixing true `EMA 200` convergence across both the chart and live `TAIndicatorsPlugin` (eliminating silent `EMA 50` fallback) and aligning **00:00 UTC Daily-Reset Session VWAP**, **Bollinger Bands (20,2)**, **Wilder RSI(14)**, and **MACD(12,26,9)**.
  - **3-Tier Real Exchange Failover** (`Binance data-api` -> `Bybit V5` -> `OKX V5`) + **Dual-Stream WebSocket** (`@miniTicker` + `@bookTicker` for live best bid/ask/spread + automatic **Bybit V5 WS failover**) + **OHLCV Anomaly Guard** + **Boot-Time 5-Pair Hydration** + **UTC Candle Rollover**.
- **Pro TradingView Lightweight Charts v5 Suite & 60fps Motion (`dashboard/ui/index.html`, `dashboard/api/app.py`):**
  - Sub-second live candle streaming via `1.0s` `rAF`-batched SSE (preserving user zoom/pan), floating OHLCV Crosshair HUD, `5M–1D` timeframes, `Candles / Heikin-Ashi / Area`, `LOCAL (BST) / UTC` timezone toggle, on-chart **`S+` & Liquidity Sweep Signal Markers**, **`OFF | RSI 14 | MACD`** synchronized sub-pane, **Live Top-5 L2 Orderbook Depth Ladder + Taker Flow**, **5-Pair 24h SVG Sparklines**, live Candle Close & Funding countdowns, **1-Tap Mobile Fullscreen Chart**, GPU price tick flashes, shimmer loaders, and floating toast notifications (`0` console errors, `0` horizontal overflow at `375×812` & `1440×920`).
- **Zero-API Quant Bull vs. Bear Debate + 1-Tap Google AI Pro Bridge (`intelligence/ai_council.py`):** Works out-of-the-box with **0 API keys** (`AI: QUANT+PRO`): every `Deep Analyze (8-Pt)` generates deterministic 3-point Bull & Bear cases + Change-of-Mind invalidation, while **`Ask Gemini Pro`** copies a structured 8-Point Shield prompt for **Google AI Pro** (`gemini.google.com/app` / `aistudio.google.com`) and logs verdicts straight into Cloud Firestore.
- **`S+ ULTRA` Precision Decision Engine & Permanent Cloud Memory (`plugins/ta_indicators/adapter.py`, `core/firestore_sync.py`, `firestore.rules`):** Audited across 21,500 real Binance candles with positive OOS Expectancy on 5/5 pairs ([reports/backtest_v7_s_plus.md](reports/backtest_v7_s_plus.md)), backed by server-only Firestore Enterprise `apex-quant-db` (`firestore.rules` audited `5/5`).

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and [design-system/apex-quant-lab/MASTER.md](design-system/apex-quant-lab/MASTER.md).
