# Agent-Native Modular Quant OS (v7.3.0 — Mobile PWA, Live Price Alerts, Pro Trade Manager & 10-Pair Universe)

Institutional-grade, real-data **Crypto Quant & AI Decision Terminal** built strictly for **Paper/Demo Mode** and **Co-Pilot Human-in-the-Loop** execution — designed to run at **\$0/month** on Google Cloud Starter Tier + Firestore Enterprise with your existing **Google AI Pro** account and **zero paid third-party APIs**.

## Quick Start
```bash
./scripts/start.sh
```
Open `http://127.0.0.1:8000` (user: `admin`, password in `.env`).

## Highlights (`v7.3.0`)
- **Installable Mobile PWA (`dashboard/api/app.py`, `dashboard/ui/index.html`):**
  - Unauthenticated `/manifest.webmanifest`, crisp `/icon.svg`, and network-first `/sw.js` with `worker-src 'self'` CSP — installable directly on Android/iOS Home Screen as a standalone OLED mobile trading app (`0` console errors, `0` horizontal overflow at `375×812`).
- **Autonomous 60s `S+ ULTRA` Background Radar & Custom Price Alerts (`core/db.py`, `core/firestore_sync.py`, `intelligence/knowledge_base.py`, `dashboard/api/app.py`):**
  - Persistent SQLite + Firestore-synced `price_alerts` (`ABOVE` / `BELOW`) evaluated on every sub-second WebSocket tick, streaming instant `triggered_alerts` over SSE with a synthesized **Web Audio API chime** + Sound Bell toggle (`ON/OFF`), **1-Tap `Alert at Trigger`**, purple dashed **`ALERT`** lines directly on the Pro Chart, and autonomous 60s `S+ ULTRA` background Telegram radar.
- **Pro Active Trade Manager & Closed-Trade Analytics (`intelligence/paper_broker.py`, `intelligence/knowledge_base.py`, `dashboard/ui/index.html`):**
  - Fixes Firestore cloud sync on automatic `TP1_PARTIAL_BREAKEVEN`, `ATR_TRAIL_UPDATE`, and `TP2_FULL_EXIT` so Cloud Run cold starts never lose a Breakeven lock.
  - Adds **1-Tap `SL -> BE`** (`POST /api/positions/{id}/breakeven`) on active demo positions, **Per-Pair Closed Paper Analytics** in Tab 5, and **1-Tap CSV Journal Export** (`GET /api/journal/export.csv`).
- **Expanded 10-Pair Live Universe & Full H1 2027 Macro Calendar (`connectors/exchanges/ws_stream.py`, `dashboard/api/sync_worker.py`, `config/events_calendar.json`):**
  - Adds **`+5 Live Alts`** (`AVAX/USDT`, `LINK/USDT`, `SUI/USDT`, `DOGE/USDT`, `ADA/USDT`) alongside the 5 Core pairs with live WS streams and lazy on-demand 250-bar hydration, plus **16 high-impact H1 2027 US FOMC, CPI, and NFP** macro veto timestamps.
- **100% Real-Time 3-Tier Live Charts & Google AI Pro Zero-API Mode (`core/indicators.py`, `intelligence/ai_council.py`):**
  - True 250-bar `EMA 20/50/200`, 00:00 UTC Session VWAP, `RSI 14 / MACD` sub-pane, Top-5 L2 Orderbook Depth Ladder, 24h Sparklines, 3-Tier Exchange Failover (`Binance -> Bybit V5 -> OKX V5`), and Zero-API Quant Bull/Bear Debate + 1-Tap `Ask Gemini Pro` bridge.

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and [design-system/apex-quant-lab/MASTER.md](design-system/apex-quant-lab/MASTER.md).
