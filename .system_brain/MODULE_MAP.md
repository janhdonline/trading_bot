# System Brain: Module Map (v3.0)

- `core/schemas.py`: Pure Pydantic v2 contracts (`MarketSnapshot` w/ L2 & CVD, `PluginSignal`, `FactSheet` w/ Confluence & Brier, `TradeDossier`, `RiskVerdict`).
- `core/interfaces.py`: Abstract base classes (`BasePlugin`, `BaseExchange`, `BaseSocialFeed`, `BaseLLM`).
- `core/risk_engine.py`: SHA-256 config lock, `0.5%–1.0%` sizing, `2.5%` heat cap, hard vetoes, `SOFT`/`HARD` kill-switch.
- `core/circuit_breaker.py`: Async `3.0s` timeout and failure isolation for plugins.
- `core/registry.py`: Loads enabled modules from `config/modules.yaml` and validates `manifest.yaml`.
- `core/db.py`: SQLite WAL helper (`journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=5000`, `foreign_keys=ON`).
- `connectors/exchanges/`: `bybit_demo.py` (V5 Demo + MTF + L2 + CVD), `binance_spot.py` (Demo/Testnet + MTF + L2 + weight tracker).
- `connectors/social/`: `firewall.py`, `crypto_rss.py`, `cryptopanic.py`, `reddit_rss.py`, `telegram_sync.py`.
- `connectors/llm/`: `universal_llm.py` (Fernet decrypt, hot-reload, backoff, `UNCONFIGURED_SAFE_HOLD`).
- `connectors/integrations_store.py`: Fernet-encrypted store for Bybit Demo & Telegram credentials.
- `plugins/`: `ta_indicators/` (MTF 4h/1h/15m), `market_structure/` (BOS + Liquidity Sweeps), `orderflow_radar/` (L2 Imbalance + CVD), `derivatives_radar/`, `macro_regime/`, `ml_regime_calibrator/` (Kaufman ER + Z-score), `backtest_engine/` (Walk-Forward OOS + fees/slippage), `quantstats_report/`.
- `intelligence/`: `confluence_gate.py` (6-layer >=85/100 abstention gate), `fact_builder.py`, `ai_council.py`, `knowledge_base.py` (Shadow Tracker, Loss Autopsy, Brier Score & Confidence Calibration).
- `dashboard/`: `api/` (`app.py`, `sync_worker.py`) and `ui/index.html` (Lightweight Charts v5 + 6-Layer Confluence & Walk-Forward Lab).
