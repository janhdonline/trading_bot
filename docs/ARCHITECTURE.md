# Architecture — Agent-Native Modular Quant OS (v2.5)

## Layer Breakdown
- **Layer 1 (`core/`, `config/`, `.system_brain/`):** Pure Pydantic v2 contracts, SHA-256 locked `risk_limits.json`, deterministic `RiskEngine`, async `CircuitBreaker` (`3.0s` timeout), `ModuleRegistry`, and SQLite WAL `db.py`.
- **Layer 2 (`connectors/`, `plugins/`):** Bybit V5 Demo (`enable_demo_trading(True)`), Binance Demo (`X-MBX-USED-WEIGHT` tracking), `<untrusted_market_data>` tag-stripping firewall, free RSS feeds, and 4 starter plugins (`ta_indicators` via `pandas-ta-classic`, `market_structure`, `derivatives_radar`, `macro_regime`).
- **Layer 3 (`connectors/llm/`, `intelligence/`):** Fernet-encrypted `UniversalLLMClient`, concurrent `FactBuilder`, Anti-Sycophancy `AICouncil` (Bull vs. Bear with mandatory `change_of_mind_condition` + Chief Risk Judge), and SQLite WAL `KnowledgeBase` with Shadow Tracking & Loss Autopsy.
- **Layer 4 (`dashboard/`, `Dockerfile`, `docker-compose.yml`):** FastAPI with HTTP Basic Auth + session cookie, 5-attempt/min IP lockout, CSP, CSRF header, SSE `/api/stream`, and TradingView Lightweight Charts v5 SPA.
- **Layer 5 (`plugins/quantstats_report/`, `scripts/`, `docs/`):** `quantstats>=0.0.83` analytics, backup/restore verification, VPS deploy & watchdog scripts.
