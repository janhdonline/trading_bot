# Agent-Native Modular Quant OS (v8.0.0 — Institutional 4-TF Structure, Smart Trigger Execution, Correlation Guard & Cloud Persistence)

Institutional-grade, real-data **Crypto Quant & AI Decision Terminal** built strictly for **Paper/Demo Mode** and **Co-Pilot Human-in-the-Loop** execution — designed to run at **\$0/month** on Google Cloud Starter Tier + Firestore Enterprise with your existing **Google AI Pro** account and **zero paid third-party APIs**.

## Quick Start
```bash
./scripts/start.sh
```
Open `http://127.0.0.1:8000` (user: `admin`, password in `.env`).

## Highlights (`v8.0.0`)
- **4-Timeframe (`1D/4H/1H/15M`) Market Structure, Volume Profile & FVG (`core/indicators.py`, `plugins/market_structure/adapter.py`, `plugins/ta_indicators/adapter.py`):**
  - 24-bin Volume Profile (`POC`, `VAH`, `VAL` enclosing 70% value area), unmitigated 3-candle Bullish/Bearish Fair Value Gaps (`FVG`), `1D` `PDH/PDL` liquidity sweep detection, `1D/4H/1H/15M` MTF bias stack, symmetric `ConfluenceGate` `SHORT` alignment (`score <= 48.0`), and live `VP (POC)` & `FVG` Pro Chart overlays.
- **Smart Armed Conditional Trigger Orders & 6 bps Fee Realism (`intelligence/paper_broker.py`, `intelligence/knowledge_base.py`, `dashboard/api/app.py`, `dashboard/ui/index.html`):**
  - 1-Tap **`Arm @ Trigger`** (`POST /api/orders/arm`) persists conditional pullback/breakout orders (`ARMED -> FILLED / INVALIDATED / CANCELED / EXPIRED`) to SQLite + Cloud Firestore, evaluated on every live WebSocket tick with automatic invalidation before entry, live `RiskEngine` re-check at fill, `TP1=1.0R` (`50%` partial + fee-covered `BE+` lock), `TP2=2.5R` runner, `6 bps` entry/exit fee realism, and UTC-anchored daily equity baselines.
- **72h Cross-Pair Return Correlation Guard & 10-Pair Audited Walk-Forward Edge (`core/risk_engine.py`, `config/empirical_edge_v8.json`, `reports/backtest_v8_10pairs.md`):**
  - Timestamp-aligned 72-bar Pearson return correlation across all 10 live WebSocket pairs; enforces `VETO_HIGH_CORRELATION_CLUSTER` when open + new same-side exposure across correlated peers (`corr >= 0.82`) exceeds `1.50%` equity risk.
  - Audited `43,000` real 1H candles (`4,300` bars × 10 pairs) with 70/30 Walk-Forward OOS + 500x Monte Carlo (`TIER_1`: `BTC, ETH, SOL, BNB, AVAX, SUI`; `CAUTION`: `XRP, LINK, DOGE, ADA`), plus 1-Tap **`Scan All 10`** (`POST /api/scan-all` `scope="all"`).
- **Cloud-Persistent Fernet Settings, Unbiased Brier Calibration & 2-Way Telegram Co-Pilot (`connectors/llm/universal_llm.py`, `connectors/integrations_store.py`, `core/registry.py`, `connectors/social/telegram_sync.py`):**
  - Deterministic PBKDF2-HMAC-SHA256 Fernet key derivation + Firestore `system_state` mirroring for LLM keys, Telegram/Bybit Demo integrations, and Plugin weights across Cloud Run scale-to-zero cold starts, hot-reloaded Telegram poller (`/status`, `/scan`, `/scan10`, `/positions`, `/orders`, `/be`, `/kill`, and live risk-checked `approve:<id>`), unbiased directional outcome scoring, and per-plugin empirical hit-rate attribution.

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and [design-system/apex-quant-lab/MASTER.md](design-system/apex-quant-lab/MASTER.md).
