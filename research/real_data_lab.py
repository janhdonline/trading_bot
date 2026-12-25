from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from connectors.exchanges.public_feed import PublicMarketFeed
from core.schemas import OHLCVBar
from plugins.backtest_engine.adapter import run_backtest

CACHE_DIR = Path("shared_state/market_cache")
DEFAULT_SYMBOLS = ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT", "XRP/USDT"]


def cache_path_for(symbol: str, interval: str = "1h", cache_dir: Path = CACHE_DIR) -> Path:
    safe = symbol.replace("/", "_")
    return cache_dir / f"{safe}_{interval}.json"


def save_cached_bars(
    symbol: str, bars: list[OHLCVBar], interval: str = "1h", cache_dir: Path = CACHE_DIR
) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_path_for(symbol, interval, cache_dir)
    path.write_text(json.dumps([b.model_dump() for b in bars]), encoding="utf-8")
    return path


def load_cached_bars(
    symbol: str, interval: str = "1h", cache_dir: Path = CACHE_DIR
) -> list[OHLCVBar]:
    path = cache_path_for(symbol, interval, cache_dir)
    if not path.exists():
        return []
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [OHLCVBar(**row) for row in raw]


async def fetch_or_load_real_history(
    symbol: str,
    interval: str = "1h",
    total_bars: int = 4300,
    force_refresh: bool = False,
    cache_dir: Path = CACHE_DIR,
) -> tuple[list[OHLCVBar], str]:
    if not force_refresh:
        cached = load_cached_bars(symbol, interval, cache_dir)
        if len(cached) >= total_bars:
            return cached[-total_bars:], "real_binance_cache"
    feed = PublicMarketFeed()
    bars = await feed.fetch_historical_klines(symbol, interval=interval, total_bars=total_bars)
    if bars:
        save_cached_bars(symbol, bars, interval, cache_dir)
    return bars, "real_binance_vision"


async def run_real_data_audit(
    symbols: list[str] | None = None,
    total_bars: int = 4300,
    report_path: Path = Path("reports/backtest_v6_sniper.md"),
) -> list[dict[str, Any]]:
    pairs = symbols or DEFAULT_SYMBOLS
    sniper_results: list[dict[str, Any]] = []
    v5_results: list[dict[str, Any]] = []
    for sym in pairs:
        bars, src = await fetch_or_load_real_history(sym, interval="1h", total_bars=total_bars)
        s6 = await run_backtest(
            sym,
            bars,
            equity_usd=10000.0,
            data_source=src,
            bidirectional=True,
            strategy="sniper_sweep",
        )
        v5 = await run_backtest(
            sym,
            bars,
            equity_usd=10000.0,
            data_source=src,
            bidirectional=True,
            strategy="trend_momentum",
        )
        sniper_results.append(s6)
        v5_results.append(v5)

    lines = [
        "# Honest 6-Month Sniper Precision Audit (`v6.0 Sniper Sweep` vs `v5.0 Trend Momentum`)",
        "",
        f"- **Generated (UTC):** `{datetime.now(timezone.utc).isoformat()}`",
        f"- **Data Source:** Real hourly OHLCV from `data-api.binance.vision` "
        f"(~{total_bars}h / pair)",
        "- **v6.0 Sniper Execution Model:** Zero-lookahead Macro `EMA200` + RSI Panic Pullback "
        "Sweep (`<36` / `>64`) + Engulfing Reversal Close, `2.2*ATR14` stop, `TP1 1.5R` "
        "(50% + Breakeven), `TP2 2.5R` runner, `0.06%/side` taker fees, `0.03%` slippage, "
        "`0.75%` risk sizing via `core/risk_engine.py`",
        "- **Monte Carlo:** 500 bootstrap resamples for 95th-percentile Max Drawdown",
        "",
        "## v6.0 Sniper Sweep (`LONG` + `SHORT`) vs v5.0 Summary",
        "",
        "| Pair | Bars | Sniper Trades (OOS) | Win Rate | Profit Factor | OOS Exp % | "
        "MC P95 DD % | v6.0 Sniper Equity | v5.0 Trend Equity |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r, prev in zip(sniper_results, v5_results, strict=True):
        wr = r["metrics"]["win_rate_pct"]
        lines.append(
            f"| {r['symbol']} | {r['bars_tested']} | "
            f"{r['trades_simulated']} ({r['oos_trades']}) | {wr:.1f}% | "
            f"{r['profit_factor']:.2f} | {r['oos_expectancy_pct']:+.3f}% | "
            f"{r['monte_carlo_p95_dd_pct']:.2f}% | "
            f"${r['ending_equity_usd']:,.2f} | ${prev['ending_equity_usd']:,.2f} |"
        )
    lines.extend(
        [
            "",
            "> **Honest Interpretation:** These numbers are unedited 6-month real Binance "
            "historical results across both bull and bear regimes with realistic taker fees "
            "and slippage. Past performance never guarantees future live returns.",
            "",
        ]
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return sniper_results


if __name__ == "__main__":
    asyncio.run(run_real_data_audit())
