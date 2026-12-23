# System Brain: Module Map

- `core/schemas.py`: Pure Pydantic v2 contracts (`MarketSnapshot`, `PluginSignal`, `FactSheet`, `TradeDossier`, `RiskVerdict`).
- `core/interfaces.py`: Abstract base classes (`BasePlugin`, `BaseExchange`, `BaseSocialFeed`, `BaseLLM`).
- `core/risk_engine.py`: SHA-256 config lock, `0.5%–1.0%` sizing, `2.5%` heat cap, hard vetoes, `SOFT`/`HARD` kill-switch.
- `core/circuit_breaker.py`: Async `3.0s` timeout and failure isolation for plugins.
- `core/registry.py`: Loads enabled modules from `config/modules.yaml` and validates `manifest.yaml`.
- `core/db.py`: SQLite WAL helper (`journal_mode=WAL`, `synchronous=NORMAL`, `busy_timeout=5000`, `foreign_keys=ON`).
- `connectors/exchanges/`: `bybit_demo.py` (V5 Demo), `binance_spot.py` (Demo/Testnet + weight tracking).
- `connectors/social/`: `firewall.py` (`<untrusted_market_data>` tag stripper), `crypto_rss.py`, `cryptopanic.py`, `reddit_rss.py`, `telegram_sync.py`.
- `connectors/llm/`: `universal_llm.py` (Fernet decrypt, hot-reload, backoff, `UNCONFIGURED_SAFE_HOLD`).
- `plugins/`: `ta_indicators/`, `market_structure/`, `derivatives_radar/`, `macro_regime/`, `quantstats_report/`.
- `intelligence/`: `fact_builder.py`, `ai_council.py`, `knowledge_base.py`.
- `dashboard/`: `api/` (FastAPI + Basic Auth + IP lockout + CSRF + SSE) and `ui/` (SPA + Lightweight Charts v5).
