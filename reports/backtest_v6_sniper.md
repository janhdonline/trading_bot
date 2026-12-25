# Honest 6-Month Sniper Precision Audit (`v6.0 Sniper Sweep` vs `v5.0 Trend Momentum`)

- **Generated (UTC):** `2026-12-25T06:16:01.845672+00:00`
- **Data Source:** Real hourly OHLCV from `data-api.binance.vision` (~4300h / pair)
- **v6.0 Sniper Execution Model:** Zero-lookahead Macro `EMA200` + RSI Panic Pullback Sweep (`<36` / `>64`) + Engulfing Reversal Close, `2.2*ATR14` stop, `TP1 1.5R` (50% + Breakeven), `TP2 2.5R` runner, `0.06%/side` taker fees, `0.03%` slippage, `0.75%` risk sizing via `core/risk_engine.py`
- **Monte Carlo:** 500 bootstrap resamples for 95th-percentile Max Drawdown

## v6.0 Sniper Sweep (`LONG` + `SHORT`) vs v5.0 Summary

| Pair | Bars | Sniper Trades (OOS) | Win Rate | Profit Factor | OOS Exp % | MC P95 DD % | v6.0 Sniper Equity | v5.0 Trend Equity |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BTC/USDT | 4300 | 19 (6) | 63.2% | 1.91 | +1.112% | -4.76% | $10,566.81 | $9,591.98 |
| ETH/USDT | 4300 | 22 (8) | 54.5% | 1.12 | -0.137% | -7.35% | $10,093.39 | $10,078.87 |
| SOL/USDT | 4300 | 20 (8) | 55.0% | 1.34 | +0.296% | -6.01% | $10,248.75 | $9,932.74 |
| BNB/USDT | 4300 | 14 (7) | 64.3% | 2.14 | +0.740% | -4.32% | $10,507.89 | $9,379.94 |
| XRP/USDT | 4300 | 16 (8) | 50.0% | 1.39 | +0.144% | -5.84% | $10,250.88 | $9,892.58 |

> **Honest Interpretation:** These numbers are unedited 6-month real Binance historical results across both bull and bear regimes with realistic taker fees and slippage. Past performance never guarantees future live returns.
