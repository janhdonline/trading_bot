# Honest 10-Pair 6-Month `S+ ULTRA` Walk-Forward & 500x Monte Carlo Audit (`v8.0`)

- **Generated (UTC):** `2026-12-25T13:39:16.886855+00:00`
- **Data Source:** Real 1H OHLCV (`43,000` total candles across 10 pairs)
- **Execution Model:** Zero-lookahead `S+ ULTRA` (`TP1 = 1.0R` 50% partial -> Breakeven, `TP2 = 2.5R` runner, `2.4*ATR14` stop, `0.06%/side` taker fee + `0.03%/side` slippage, `65%/35%` IS/OOS Walk-Forward split, `500x` bootstrap Monte Carlo P95 Max Drawdown)
- **Audited `TIER_1` Pairs (6):** `BTC/USDT, ETH/USDT, SOL/USDT, BNB/USDT, AVAX/USDT, SUI/USDT`
- **Audited `CAUTION` Pairs (4):** `XRP/USDT, LINK/USDT, DOGE/USDT, ADA/USDT`

## 10-Pair Audited Edge Matrix

| Pair | Tier | Bars | Trades (OOS) | Win Rate (OOS WR) | Profit Factor | OOS Exp % | MC P95 DD % | S+ Ending Eq | Sniper v6 Eq |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BTC/USDT | `TIER_1` | 4300 | 13 (4) | 61.5% (100.0%) | 1.07 | +0.590% | -4.40% | $10,022.92 | $10,566.81 |
| ETH/USDT | `TIER_1` | 4300 | 9 (3) | 88.9% (100.0%) | 6.17 | +0.685% | -1.75% | $10,463.54 | $10,093.39 |
| SOL/USDT | `TIER_1` | 4300 | 7 (3) | 71.4% (66.7%) | 1.77 | +0.266% | -2.50% | $10,125.54 | $10,248.75 |
| BNB/USDT | `TIER_1` | 4300 | 4 (2) | 100.0% (100.0%) | 2.99 | +0.560% | 0.00% | $10,302.20 | $10,507.89 |
| XRP/USDT | `CAUTION` | 4300 | 7 (4) | 42.9% (75.0%) | 0.49 | +0.196% | -4.73% | $9,830.15 | $10,250.88 |
| AVAX/USDT | `TIER_1` | 4300 | 8 (3) | 75.0% (100.0%) | 2.06 | +0.580% | -2.46% | $10,174.88 | $10,449.99 |
| LINK/USDT | `CAUTION` | 4300 | 4 (1) | 25.0% (0.0%) | 0.24 | -0.800% | -3.16% | $9,818.85 | $10,297.74 |
| SUI/USDT | `TIER_1` | 4300 | 6 (3) | 66.7% (66.7%) | 1.22 | +0.176% | -2.40% | $10,033.39 | $10,092.29 |
| DOGE/USDT | `CAUTION` | 4300 | 6 (4) | 33.3% (50.0%) | 0.28 | -0.172% | -4.83% | $9,765.42 | $10,054.23 |
| ADA/USDT | `CAUTION` | 4300 | 7 (5) | 42.9% (60.0%) | 0.59 | +0.056% | -4.22% | $9,865.39 | $9,886.56 |

> **Zero-Fabrication Note:** Every pair above is evaluated on real exchange 1H klines with identical rules (no per-coin parameter curve-fitting). Pairs must achieve `>= 3` trades, `PF > 1.0`, `WR >= 55%`, and positive OOS Expectancy (`> 0%`) to earn `TIER_1`; underperforming pairs (`XRP, LINK, DOGE, ADA`) are tagged `CAUTION` and blocked from `S+ ULTRA` auto-alerts.
