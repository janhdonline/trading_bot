from __future__ import annotations

import math
from typing import Any

import pandas as pd

try:
    import quantstats as qs
except ImportError:
    qs = None


def compute_performance_report(returns_pct: list[float]) -> dict[str, Any]:
    """Compute portfolio analytics using quantstats>=0.0.83 (with lightweight pandas fallback)."""
    if not returns_pct:
        return {
            "total_trades": 0,
            "win_rate_pct": 0.0,
            "max_drawdown_pct": 0.0,
            "sharpe": 0.0,
            "cumulative_return_pct": 0.0,
        }

    idx = pd.date_range("2026-01-01", periods=len(returns_pct), freq="D")
    series = pd.Series([r / 100.0 for r in returns_pct], index=idx)

    if qs is not None:
        win_rate = float(qs.stats.win_rate(series) * 100.0)
        max_dd = float(qs.stats.max_drawdown(series) * 100.0)
        sharpe_val = qs.stats.sharpe(series)
        sharpe = float(sharpe_val) if pd.notna(sharpe_val) else 0.0
    else:
        win_rate = float((series > 0).mean() * 100.0)
        equity = (1.0 + series).cumprod()
        peak = equity.cummax()
        max_dd = float(((equity - peak) / peak).min() * 100.0)
        std = float(series.std(ddof=1)) if len(series) > 1 else 0.0
        sharpe = float((series.mean() / std) * math.sqrt(252.0)) if std > 0 else 0.0

    cum_ret = float(((1.0 + series).prod() - 1.0) * 100.0)

    return {
        "total_trades": len(returns_pct),
        "win_rate_pct": round(win_rate, 2),
        "max_drawdown_pct": round(max_dd, 2),
        "sharpe": round(sharpe, 2),
        "cumulative_return_pct": round(cum_ret, 2),
    }
