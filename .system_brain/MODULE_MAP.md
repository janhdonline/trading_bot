# System Brain: Module Map (v9.0)

- `core/schemas.py`: Pure Pydantic v2 contracts (`MarketSnapshot` w/ L2 & CVD, `PluginSignal`, `FactSheet` w/ `macro_context`, `TradeDossier`, `RiskVerdict`, `AgentHeartbeat`, `ProDecisionBrief`).
- `core/risk_engine.py`: SHA-256 config lock, `0.5%–1.0%` sizing, `2.5%` heat cap, `1.5%` 72h correlation cluster cap, `-2.0%` daily drawdown auto `SOFT` kill-switch, `demo_only` / `live_spot_copilot` modes.
- `core/db.py` & `core/firestore_sync.py`: SQLite WAL (`system_state`, `trade_journal`, `demo_positions`, `pending_orders`, `price_alerts`, `live_order_intents`) + Firestore Enterprise cloud persistence.
- `connectors/macro/`: `intermarket_feed.py` (DXY/QQQ/US10Y/Gold), `econ_calendar.py` (USD high-impact blackout), `fundamental_sentiment_feed.py` (DeFiLlama stablecoins + Fear & Greed + black-swan).
- `connectors/exchanges/`: `public_feed.py`, `ws_stream.py` (10-pair live WebSocket), `binance_spot_filters.py` (`SymbolFilterSpec`, `LivePinGuard`), `binance_live_spot.py` (`BinanceLiveSpotBroker` with 7 fail-safes & Split-2× OCO), `bybit_demo.py`, `binance_spot.py`.
- `connectors/social/telegram_sync.py`: Strict `chat_id` lock + BST Co-Pilot commands (`/status`, `/scan`, `/scan10`, `/positions`, `/orders`, `/be`, `/kill`, `/brief`, `/macro`, `/psych`, `/agents`, `/weekly`, `/live_status`).
- `intelligence/`: `session_filter.py` (DST-aware ICT London/NY Killzones & `format_bst`), `discipline_guard.py` (Tilt Lock, 3/day cap, FOMO/spread/vol, DD throttle), `confluence_gate.py`, `fact_builder.py`, `ai_council.py`, `knowledge_base.py`, `paper_broker.py`.
- `agents/`: `macro_scout_bot.py`, `scanner_bot.py`, `risk_psych_guardian_bot.py`, `chief_desk_agent.py`, `execution_copilot_bot.py`.
- `dashboard/`: `api/app.py` (v9.0 Pro Desk + Live Spot endpoints + `/sw.js` + `/pro_desk_v9.js`), `api/sync_worker.py`, `ui/index.html`, `ui/pro_desk_v9.js`.
- `scripts/verify_upgrade.sh`: Automated L12 gate (`ruff`, `sha256sum`, `pytest`).
