# Pinned Library & Stack Versions (2026 Verified)

| Component | Pin / Standard | Notes |
| :--- | :--- | :--- |
| Python | `>=3.11` (VM: `3.12.16`) | Strict typing, Pydantic v2 |
| Pydantic | `>=2.7` | Strict JSON validation for AI Council |
| FastAPI / Uvicorn | `>=0.115.0` / `>=0.30.0` | Async API + SSE `/api/stream` |
| CCXT | `>=4.4.0` | Bybit V5 `enable_demo_trading(True)` |
| Technical Analysis | `pandas-ta-classic>=0.3.0` | Replaces abandoned `pandas-ta` |
| Analytics | `quantstats>=0.0.83` | Compatible with pandas 2.x |
| Charting | Lightweight Charts v5 (UMD/ESM) | Unified `addSeries()` + `createSeriesMarkers()` |
| Database | SQLite 3 WAL mode | Directory bind-mount `./shared_state:/app/shared_state` |
