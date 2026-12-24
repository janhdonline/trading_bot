# Agent-Native Modular Quant OS (v3.1.0)

Production-polished, modular **Crypto Quant & AI Decision Framework** built for **Paper/Demo Mode only** and **Co-Pilot Human-in-the-Loop** execution.

## Quick Start
```bash
./scripts/start.sh
```
Then open `http://127.0.0.1:8000` (user: `admin`, password in `.env`).

## Highlights (`v3.1.0`)
- **6-Layer High-Selectivity Confluence Gate (`intelligence/confluence_gate.py`):** Abstains (`WAIT — NO CLEAR EDGE`) unless weighted confluence `>= 85/100`, `>= 4/6` uncorrelated plugins agree, MTF (`4h / 1h / 15m`) aligns, and zero risk vetoes are active.
- **Full 5-Second Decision Dashboard:** TradingView Lightweight Charts v5 with **Entry / SL / TP1** price-line overlays, live **SSE** stream, dynamic Demo Equity sizing, **Why It Works vs. Key Risks**, Bull/Bear AI Debate, **FOMC/CPI Countdown**, **Plugin Weight Sliders & Latency**, **`Fetch Models`**, and **Walk-Forward Simulated Trades Table**.
- **Walk-Forward Out-of-Sample Backtest & Brier Calibration:** Zero-lookahead bar-by-bar SL/TP simulation (`0.06%/side` fees + `0.03%` slippage) + SQLite WAL Shadow Tracker (`+1h/+6h/+24h`), Loss Autopsy, and empirical **Brier Score**.
- **Hard Invariants & Security:** SHA-256 locked `risk_limits.json`, SQLite-persisted `SOFT`/`HARD` Kill-Switch (`RESUME` required), Fernet-encrypted masked secrets, IP lockout, CSRF, and `<untrusted_market_data>` prompt-injection firewall.

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).
