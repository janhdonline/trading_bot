# Honest Multi-Month Real-Data Walk-Forward & Monte Carlo Audit (`v4.0`)

- **Generated (UTC):** `2026-12-24T19:24:35.055248+00:00`
- **Data Source:** Real hourly OHLCV from `data-api.binance.vision`
- **Execution Model:** Zero-lookahead bar-by-bar SL/TP, `0.06%/side` fees, `0.03%` slippage, `0.75%` risk sizing via `core/risk_engine.py`
- **Monte Carlo:** 500 bootstrap resamples for 95th-percentile Max Drawdown

| Pair | Bars | Trades (OOS) | Win Rate | Profit Factor | OOS Exp % | MC P95 DD % | Max Loss Streak | Ending Equity |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| BTC/USDT | 1500 | 16 (8) | 25.0% | 0.11 | -0.344% | -8.42% | 7 | $9,436.77 |
| ETH/USDT | 1500 | 16 (8) | 37.5% | 0.30 | -0.121% | -5.89% | 4 | $9,681.91 |
| SOL/USDT | 1500 | 12 (5) | 25.0% | 0.31 | -0.247% | -5.37% | 6 | $9,711.45 |
| BNB/USDT | 1500 | 16 (8) | 20.0% | 0.07 | -0.236% | -7.05% | 5 | $9,511.10 |
| XRP/USDT | 1500 | 17 (8) | 23.5% | 0.24 | -0.220% | -6.76% | 6 | $9,593.22 |

> **Honest Interpretation:** These numbers are unedited real historical results including fees and slippage. Use them to guide pair selection and plugin weight tuning—never assume past backtests guarantee future live returns.
