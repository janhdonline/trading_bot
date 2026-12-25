# Agent-Native Modular Quant OS (v7.0.0 — S+ ULTRA Precision Engine & UI/UX Pro Max Terminal)

Institutional-grade, real-data **Crypto Quant & AI Decision Terminal** built strictly for **Paper/Demo Mode** and **Co-Pilot Human-in-the-Loop** execution.

## Quick Start
```bash
./scripts/start.sh
```
Open `http://127.0.0.1:8000` (user: `admin`, password in `.env`).

## Highlights (`v7.0.0`)
- **`S+ ULTRA` Precision Decision Engine (`plugins/ta_indicators/adapter.py`, `plugins/backtest_engine/adapter.py`, `intelligence/confluence_gate.py`):** Adds 4 plateau-verified institutional filters on top of Sniper Sweep: **4H HTF Trend Stack (`EMA80`/`EMA200`)**, **24h `EMA200` Directional Slope**, **Reversal Volume Climax (`>= 1.10× MA20` + `ADX >= 15`)**, and **Fast Breakeven Protection (`SL 2.4×ATR14`, `TP1 1.0R` 50% -> Breakeven, `TP2 2.5R`)**. Audited across **21,500 real Binance hourly candles** with `0.06%/side` fee + `0.03%` slippage: **5/5 pairs delivered positive Out-of-Sample Expectancy** (`ETH 88.9% WR / PF 6.17`, `BNB 100% WR / PF 2.99`, `SOL 71.4% WR / PF 1.77`, `BTC 61.5% WR / OOS +0.590%`, `XRP` explicitly tagged `CAUTION`). See [reports/backtest_v7_s_plus.md](reports/backtest_v7_s_plus.md).
- **8-Point Institutional Confirmation Shield & Cross-Exchange Basis Guard (`connectors/exchanges/public_feed.py`, `intelligence/confluence_gate.py`):** Extracts live Bybit V5 `markPrice`, computes real Binance/Bybit cross-exchange basis spread (vetoing `> 0.35%` dislocations), tracks live 1h OI Delta & Retail Long/Short Crowding Ratio, and grades setups into `S+ ULTRA`, `S-TIER`, `A+`, `WATCHLIST`, or `NO_TRADE`.
- **`UI/UX Pro Max` OLED Financial Terminal (`dashboard/ui/index.html`, `design-system/apex-quant-lab/MASTER.md`):** Redesigned using `nextlevelbuilder/ui-ux-pro-max-skill` tokens (`#020617` / `#0E1223`, `IBM Plex Sans` + `JetBrains Mono` `tabular-nums`, WCAG AA `>= 4.5:1` dark contrast, zero-emoji unified SVG icons, Executive 3-Second Verdict Banner, visual Retail Crowding meter, collapsible deep-dive accordions, `>= 44px` mobile touch targets, and zero horizontal overflow verified at `375px`, `390px`, and `1440px`).
- **Permanent Cloud Memory via Free Starter Tier Firestore (`core/firestore_sync.py`, `firestore.rules`):** Zero-extra-dependency Firestore Enterprise REST sync via Cloud Run IAM metadata token mirrors `system_state` (Kill-Switch), `demo_positions`, and `trade_journal` across Cloud Run cold starts. Secured by server-only `firestore.rules` (audited `5/5`).

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), and [design-system/apex-quant-lab/MASTER.md](design-system/apex-quant-lab/MASTER.md).
