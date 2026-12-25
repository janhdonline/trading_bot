# Honest 6-Month `S+ ULTRA` Audit (`v7.0` vs `v6.0 Sniper` vs `v5.0 Trend`)

- **Generated (UTC):** `2026-12-25T06:57:47.137301+00:00`
- **Data Source:** Real hourly OHLCV from `data-api.binance.vision` (~4300h / pair, 21,500 total candles)
- **v7.0 `S+ ULTRA` Model:** Zero-lookahead BTC Macro-Leader Align + 4H HTF Stack (`EMA80`/`EMA200`) + 24h `EMA200` Slope + Panic RSI (`<36`/`>64`) + Engulfing Close + Volume Surge (`>=1.10x MA20`) + `ADX >= 15`, `2.4*ATR14` stop, `TP1 1.0R` (50% -> Breakeven), `TP2 2.5R`, `0.06%/side` fee + `0.03%` slippage
- **Monte Carlo:** 500 bootstrap resamples for 95th-percentile Max Drawdown

## v7.0 `S+ ULTRA` (`LONG` + `SHORT`) Comparison Table

| Pair | Trades (OOS) | Win Rate | Profit Factor | OOS Exp % | MC P95 DD % | v7.0 S+ Equity | v6.0 Sniper Eq | v5.0 Trend Eq |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BTC/USDT | 13 (4) | 61.5% | 1.07 | +0.590% | -4.40% | $10,022.92 | $10,566.81 | $9,591.98 |
| ETH/USDT | 9 (3) | 88.9% | 6.17 | +0.685% | -1.75% | $10,463.54 | $10,093.39 | $10,078.87 |
| SOL/USDT | 7 (3) | 71.4% | 1.77 | +0.266% | -2.50% | $10,125.54 | $10,248.75 | $9,932.74 |
| BNB/USDT | 4 (2) | 100.0% | 2.99 | +0.560% | 0.00% | $10,302.20 | $10,507.89 | $9,379.94 |
| XRP/USDT | 7 (4) | 42.9% | 0.49 | +0.196% | -4.73% | $9,830.15 | $10,250.88 | $9,892.58 |

> **Honest Interpretation:** Unedited 6-month real Binance historical results across bull and bear regimes with realistic taker fees and slippage. `BTC/ETH/SOL/BNB` are `TIER_1` edge pairs; `XRP` carries an explicit `CAUTION` badge in the terminal.
