# Agent-Native Modular Quant OS (v7.1.0 — Google AI Pro Zero-API Mode + S+ ULTRA Terminal)

Institutional-grade, real-data **Crypto Quant & AI Decision Terminal** built strictly for **Paper/Demo Mode** and **Co-Pilot Human-in-the-Loop** execution — designed to run at **\$0/month** with your existing **Google AI Pro** account and **zero paid third-party APIs**.

## Quick Start
```bash
./scripts/start.sh
```
Open `http://127.0.0.1:8000` (user: `admin`, password in `.env`).

## Highlights (`v7.1.0`)
- **Zero-API Quant Bull vs. Bear Debate + 1-Tap Google AI Pro Bridge (`intelligence/ai_council.py`, `dashboard/api/app.py`, `dashboard/ui/index.html`):** Works out-of-the-box with **0 API keys** (`AI: QUANT+PRO`): every `Deep Analyze (8-Pt)` automatically generates a deterministic 3-point Bull Case, 3-point Bear Case, and Change-of-Mind Invalidation from live 8-Point Shield telemetry. Tap **`Ask Gemini Pro`** to copy a structured 8-Point Shield prompt (`GET /api/dossier-prompt`), open your **Google AI Pro** (`gemini.google.com/app` / `aistudio.google.com`), and log Gemini's verdict permanently into Firestore (`POST /api/dossier/gemini-note`).
- **Google Gemini as Default Optional API Provider (`connectors/llm/universal_llm.py`):** Sets `google_gemini` (`https://generativelanguage.googleapis.com/v1beta/openai`, `gemini-4-hydrogen` / `gemini-helium`) as the #1 preset for users who optionally connect their same `@gmail.com` account via Google AI Studio Free Tier (no card) or Google AI Pro \$10/mo credits (`GEMINI_API_KEY` env fallback supported).
- **`S+ ULTRA` Precision Decision Engine (`plugins/ta_indicators/adapter.py`, `plugins/backtest_engine/adapter.py`, `intelligence/confluence_gate.py`):** Adds 4 plateau-verified institutional filters on top of Sniper Sweep: **4H HTF Trend Stack (`EMA80`/`EMA200`)**, **24h `EMA200` Directional Slope**, **Reversal Volume Climax (`>= 1.10× MA20` + `ADX >= 15`)**, and **Fast Breakeven Protection (`SL 2.4×ATR14`, `TP1 1.0R` 50% -> Breakeven, `TP2 2.5R`)**. Audited across **21,500 real Binance hourly candles** with `0.06%/side` fee + `0.03%` slippage: **5/5 pairs delivered positive Out-of-Sample Expectancy** (`ETH 88.9% WR / PF 6.17`, `BNB 100% WR / PF 2.99`, `SOL 71.4% WR / PF 1.77`, `BTC 61.5% WR / OOS +0.590%`, `XRP` explicitly tagged `CAUTION`). See [reports/backtest_v7_s_plus.md](reports/backtest_v7_s_plus.md).
- **8-Point Institutional Confirmation Shield & Cross-Exchange Basis Guard (`connectors/exchanges/public_feed.py`, `intelligence/confluence_gate.py`):** Extracts live Bybit V5 `markPrice`, computes real Binance/Bybit cross-exchange basis spread (vetoing `> 0.35%` dislocations), tracks live 1h OI Delta & Retail Long/Short Crowding Ratio, and grades setups into `S+ ULTRA`, `S-TIER`, `A+`, `WATCHLIST`, or `NO_TRADE`.
- **`UI/UX Pro Max` OLED Financial Terminal (`dashboard/ui/index.html`, `design-system/apex-quant-lab/MASTER.md`):** Built with `nextlevelbuilder/ui-ux-pro-max-skill` tokens (`#020617` / `#0E1223`, `IBM Plex Sans` + `JetBrains Mono` `tabular-nums`, WCAG AA `>= 4.5:1` dark contrast, zero-emoji unified SVG icons, `>= 44px` mobile touch targets, zero horizontal overflow & **0 console errors** verified at `375px` and `1440px`).
- **Permanent Cloud Memory via Free Starter Tier Firestore (`core/firestore_sync.py`, `firestore.rules`):** Zero-extra-dependency Firestore Enterprise REST sync via Cloud Run IAM metadata token mirrors `system_state` (Kill-Switch), `demo_positions`, and `trade_journal` across Cloud Run cold starts. Secured by server-only `firestore.rules` (audited `5/5`).

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and [design-system/apex-quant-lab/MASTER.md](design-system/apex-quant-lab/MASTER.md).
