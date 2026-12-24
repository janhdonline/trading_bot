# System Brain: Module Map (v4.0)

- `core/schemas.py`: Pure Pydantic v2 contracts (`MarketSnapshot` w/ L2 & CVD, `PluginSignal`, `FactSheet` w/ Confluence & Brier, `TradeDossier`, `RiskVerdict`).
- `core/interfaces.py`: Abstract base classes (`BasePlugin`, `BaseExchange`, `BaseSocialFeed`, `BaseLLM`).
- `core/risk_engine.py`: SHA-256 config lock, `0.5%–1.0%` sizing, `2.5%` heat cap, `-2.0%` daily drawdown auto `SOFT` kill-switch, SQLite-persisted kill-switch, FOMC/CPI countdown.
- `core/circuit_breaker.py`: Async `3.0s` timeout and failure isolation for plugins.
- `core/registry.py`: Loads enabled modules & dynamic weights from `config/modules.yaml`.
- `core/db.py`: SQLite WAL helper (`system_state`, `trade_journal`, `demo_positions` with `tp1_hit` & `take_profit_2`).
- `connectors/exchanges/`: `public_feed.py` (zero-key real Binance `data-api.binance.vision` + Bybit V5 public L2/CVD/funding), `bybit_demo.py`, `binance_spot.py`.
- `connectors/social/`: `firewall.py`, `crypto_rss.py`, `cryptopanic.py`, `reddit_rss.py`, `telegram_sync.py` (two-way `/status`, `/scan`, `/positions`, `/kill` + inline Approve/Reject).
- `connectors/llm/`: `universal_llm.py` (Fernet decrypt, Fetch Models, hot-reload, backoff).
- `connectors/integrations_store.py`: Fernet-encrypted store for Exchange & Telegram credentials.
- `plugins/`: `ta_indicators/`, `market_structure/`, `orderflow_radar/`, `derivatives_radar/`, `macro_regime/`, `ml_regime_calibrator/`, `backtest_engine/` (Walk-Forward OOS + TP1 Breakeven + 500x Monte Carlo + Equity Curve), `quantstats_report/`.
- `intelligence/`: `confluence_gate.py`, `fact_builder.py`, `ai_council.py`, `knowledge_base.py`, `paper_broker.py` (auto SL / TP1 50% + Breakeven / TP2 + daily drawdown guard).
- `research/real_data_lab.py`: Downloads/caches 1,500+ real hourly Binance candles & generates `reports/backtest_v4_real_data.md`.
- `dashboard/`: `api/` (`app.py`, `sync_worker.py`) and `ui/index.html` (Pro Trading Terminal + Equity Curve `AreaSeries` + 5-Pair Scanner).
- `.github/workflows/ci.yml`: Automated CI running `ruff`, SHA-256 lock check, `bash -n`, and `pytest`.
