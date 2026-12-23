# Agent-Native Modular Quant OS (v3.0.0)

High-Precision, modular **Crypto Quant & AI Decision Framework** built for **Paper/Demo Mode only** and **Co-Pilot Human-in-the-Loop** execution.

## Key Capabilities (v3.0.0)
- **6-Layer High-Selectivity Confluence Gate (`intelligence/confluence_gate.py`):** Abstains (`WAIT — NO CLEAR EDGE`) unless weighted confluence `>= 85/100`, `>= 4/6` uncorrelated plugins agree, MTF (`4h / 1h / 15m`) is aligned, and zero risk vetoes are active.
- **6 Uncorrelated Analysis Plugins (`plugins/`):** Multi-Timeframe TA (`pandas-ta-classic`), Market Structure (BOS + Liquidity Sweeps), Orderflow Radar (L2 Depth Imbalance + CVD), Derivatives Radar (Funding + OI), Macro Regime (FOMC/CPI `±2h` gate), and Statistical Regime Calibrator (Kaufman Efficiency Ratio + Z-score).
- **Walk-Forward Fee & Slippage Backtest Lab (`plugins/backtest_engine/`):** Bar-by-bar SL/TP simulation with `0.06%/side` fees, `0.03%` slippage, zero lookahead bias, and Out-of-Sample (OOS) Profit Factor & Expectancy reporting via `quantstats>=0.0.83`.
- **Empirical Brier Calibration (`intelligence/knowledge_base.py`):** Tracks `+1h / +6h / +24h` Shadow & Demo outcomes, generates Loss Autopsies, and shrinks raw AI confidence toward verified empirical hit-rates.
- **Protected Core (`core/risk_engine.py`):** SHA-256 locked `risk_limits.json`, `0.5%–1.0%` sizing, `2.5%` portfolio heat cap, hard vetoes, and `SOFT`/`HARD` Kill-Switch with typed `RESUME`.

See [docs/USER_GUIDE.md](docs/USER_GUIDE.md) and [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) to get started.
