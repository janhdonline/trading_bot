# System Brain: 2026 Verified Technical Gotchas

- **Python & Packaging:** Python 3.11+, Pydantic v2 (`>=2.7`), `ccxt>=4.4`, `httpx`, `cryptography` (Fernet). Avoid Pydantic v1 syntax.
- **Technical Analysis:** Use `pandas-ta-classic` in `plugins/ta_indicators/` (never abandoned `pandas-ta`).
- **Performance Analytics:** Use `quantstats>=0.0.83` in `plugins/quantstats_report/` (older versions break on pandas 2.x).
- **Bybit V5 Demo:** Use `exchange.enable_demo_trading(True)` with `accountType='UNIFIED'` (never `set_sandbox_mode(True)`).
- **Binance Fallback:** Track `X-MBX-USED-WEIGHT` header on `demo-api.binance.com` / `testnet.binance.vision` to avoid `429`/`418`.
- **News & Social:** Default to free RSS (`crypto_rss.py`). CryptoPanic free tier is discontinued in 2026; Reddit needs exponential backoff.
- **Frontend Charting:** TradingView Lightweight Charts v5 ONLY: `chart.addSeries(LightweightCharts.CandlestickSeries, opts)` and `createSeriesMarkers()`. Never use v4 `addCandlestickSeries()` or `series.setMarkers()`.
- **SQLite WAL + Docker:** Bind-mount the entire directory `./shared_state:/app/shared_state` (never just `quant.db`). Set WAL pragmas on every connection.
- **Prompt-Injection Firewall:** Strip/escape `</untrusted_market_data>` from raw text before wrapping in `<untrusted_market_data>...</untrusted_market_data>`.
- **Shell Compatibility:** Target host uses `fish` shell. Never tell users to run `source .env`; all scripts start with `#!/usr/bin/env bash` and load `.env` internally via `set -a; source .env; set +a`.
