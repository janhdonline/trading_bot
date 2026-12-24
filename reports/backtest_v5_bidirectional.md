# Honest 6-Month Multi-Regime Bidirectional Audit (`v5.0` vs `v4.0` Long-Only)

- **Generated (UTC):** `2026-12-24T19:39:40.951025+00:00`
- **Data Source:** Real hourly OHLCV from `data-api.binance.vision` (~4300h / pair)
- **Execution Model:** Zero-lookahead Bidirectional (`LONG` + `SHORT`), `1.5*ATR14` stop floor, `TP1 2.0R` (50% + Breakeven), `1.5*ATR14` trailing runner to `TP2 3.5R`, `0.06%/side` taker fees, `0.03%` slippage, `0.75%` risk sizing via `core/risk_engine.py`
- **Monte Carlo:** 500 bootstrap resamples for 95th-percentile Max Drawdown

## v5.0 Bidirectional (`LONG` + `SHORT`) Summary

| Pair | Bars | Trades (OOS) | Long W/R (PF) | Short W/R (PF) | Total PF | OOS Exp % | MC P95 DD % | v5.0 Equity | v4.0 Long-Only Equity |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BTC/USDT | 4300 | 51 (20) | 22t 32% (0.51) | 29t 45% (1.06) | 0.78 | +0.029% | -13.69% | $9,591.98 | $9,574.79 |
| ETH/USDT | 4300 | 53 (21) | 26t 46% (1.06) | 27t 48% (1.04) | 1.05 | +0.068% | -11.35% | $10,078.87 | $10,047.14 |
| SOL/USDT | 4300 | 57 (21) | 22t 41% (1.05) | 35t 46% (0.93) | 0.98 | +0.112% | -12.53% | $9,932.74 | $10,028.64 |
| BNB/USDT | 4300 | 57 (21) | 28t 36% (0.52) | 29t 38% (0.90) | 0.72 | +0.046% | -15.50% | $9,379.94 | $9,509.51 |
| XRP/USDT | 4300 | 53 (18) | 24t 38% (1.06) | 29t 45% (0.85) | 0.96 | -0.099% | -13.84% | $9,892.58 | $10,057.32 |

> **Honest Interpretation:** These numbers are unedited 6-month real Binance historical results across both bull and bear regimes with realistic taker fees and slippage. Past performance never guarantees future live returns.
