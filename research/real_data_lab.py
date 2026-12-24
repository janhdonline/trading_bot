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
    total_bars: int = 1500,
    force_refresh: bool = False,
    cache_dir: Path = CACHE_DIR,
) -> tuple[list[OHLCVBar], str]:
    if not force_refresh:
        cached = load_cached_bars(symbol, interval, cache_dir)
        if len(cached) >= min(total_bars, 500):
            return cached[-total_bars:], "real_binance_cache"
    feed = PublicMarketFeed()
    bars = await feed.fetch_historical_klines(symbol, interval=interval, total_bars=total_bars)
    if bars:
        save_cached_bars(symbol, bars, interval, cache_dir)
    return bars, "real_binance_vision"


async def run_real_data_audit(
    symbols: list[str] | None = None,
    total_bars: int = 1500,
    report_path: Path = Path("reports/backtest_v4_real_data.md"),
) -> list[dict[str, Any]]:
    pairs = symbols or DEFAULT_SYMBOLS
    results: list[dict[str, Any]] = []
    for sym in pairs:
        bars, src = await fetch_or_load_real_history(sym, interval="1h", total_bars=total_bars)
        res = await run_backtest(sym, bars, equity_usd=10000.0, data_source=src)
        results.append(res)

    lines = [
        "# Honest Multi-Month Real-Data Walk-Forward & Monte Carlo Audit (`v4.0`)",
        "",
        f"- **Generated (UTC):** `{datetime.now(timezone.utc).isoformat()}`",
        "- **Data Source:** Real hourly OHLCV from `data-api.binance.vision`",
        "- **Execution Model:** Zero-lookahead bar-by-bar SL/TP, `0.06%/side` fees, "
        "`0.03%` slippage, `0.75%` risk sizing via `core/risk_engine.py`",
        "- **Monte Carlo:** 500 bootstrap resamples for 95th-percentile Max Drawdown",
        "",
        "| Pair | Bars | Trades (OOS) | Win Rate | Profit Factor | OOS Exp % | "
        "MC P95 DD % | Max Loss Streak | Ending Equity |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for r in results:
        wr = r["metrics"]["win_rate_pct"]
        lines.append(
            f"| {r['symbol']} | {r['bars_tested']} | "
            f"{r['trades_simulated']} ({r['oos_trades']}) | {wr:.1f}% | "
            f"{r['profit_factor']:.2f} | {r['oos_expectancy_pct']:+.3f}% | "
            f"{r['monte_carlo_p95_dd_pct']:.2f}% | {r['max_consecutive_losses']} | "
            f"${r['ending_equity_usd']:,.2f} |"
        )
    lines.extend(
        [
            "",
            "> **Honest Interpretation:** These numbers are unedited real historical results "
            "including fees and slippage. Use them to guide pair selection and plugin weight "
            "tuning—never assume past backtests guarantee future live returns.",
            "",
        ]
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines), encoding="utf-8")
    return results


if __name__ == "__main__":
    asyncio.run(run_real_data_audit())
