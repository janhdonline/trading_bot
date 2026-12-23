from __future__ import annotations

from typing import Any

from core.risk_engine import RiskEngine
from core.schemas import MarketSnapshot, OHLCVBar
from plugins.market_structure.adapter import MarketStructurePlugin
from plugins.ml_regime_calibrator.adapter import MLRegimeCalibratorPlugin
from plugins.quantstats_report.adapter import compute_performance_report
from plugins.ta_indicators.adapter import TAIndicatorsPlugin


def _profit_factor(returns_pct: list[float]) -> float:
    gross_win = sum(r for r in returns_pct if r > 0)
    gross_loss = abs(sum(r for r in returns_pct if r < 0))
    if gross_loss == 0:
        return round(gross_win, 2) if gross_win > 0 else 0.0
    return round(gross_win / gross_loss, 2)


def _expectancy(returns_pct: list[float]) -> float:
    if not returns_pct:
        return 0.0
    return round(sum(returns_pct) / len(returns_pct), 3)


async def run_backtest(
    symbol: str,
    bars: list[OHLCVBar],
    equity_usd: float = 10000.0,
    max_hold_bars: int = 12,
    fee_pct_per_side: float = 0.0006,  # 0.06% taker fee
    slippage_pct: float = 0.0003,  # 0.03% slippage per side
    oos_split_ratio: float = 0.35,
) -> dict[str, Any]:
    """Walk-forward fee & slippage-aware bar-by-bar SL/TP backtest with zero lookahead bias."""
    if len(bars) < 40:
        empty = compute_performance_report([])
        return {
            "symbol": symbol,
            "trades_simulated": 0,
            "fee_model": f"{fee_pct_per_side*100:.2f}%/side + {slippage_pct*100:.2f}% slip",
            "metrics": empty,
            "oos_metrics": empty,
            "profit_factor": 0.0,
            "expectancy_pct": 0.0,
            "oos_profit_factor": 0.0,
            "oos_expectancy_pct": 0.0,
            "trades": [],
        }

    ta_plugin = TAIndicatorsPlugin()
    ms_plugin = MarketStructurePlugin()
    reg_plugin = MLRegimeCalibratorPlugin()
    risk_engine = RiskEngine()

    split_idx = max(35, int(len(bars) * (1.0 - oos_split_ratio)))
    all_returns: list[float] = []
    oos_returns: list[float] = []
    trades: list[dict[str, Any]] = []

    i = 30
    while i < len(bars) - 2:
        # Strict zero-lookahead window: only bars up to index i
        window = bars[: i + 1]
        cur = window[-1]
        snap = MarketSnapshot(
            symbol=symbol,
            price=cur.close,
            bid=cur.close * 0.9999,
            ask=cur.close * 1.0001,
            spread_pct=0.0002,
            funding_rate=0.0001,
            ohlcv=window,
        )
        ta_sig = await ta_plugin.analyze(snap)
        ms_sig = await ms_plugin.analyze(snap)
        reg_sig = await reg_plugin.analyze(snap)

        if (
            ta_sig.bias == "BULLISH"
            and reg_sig.metrics.get("regime_quality") != "CHOP_NOISE"
            and ms_sig.metrics.get("rr_ratio", 0.0) >= 2.0
        ):
            sl = float(ms_sig.metrics.get("stop_loss", cur.close * 0.98))
            tp = float(ms_sig.metrics.get("resistance", cur.close * 1.04))
            verdict = risk_engine.evaluate(
                equity_usd=equity_usd,
                entry_price=cur.close,
                stop_loss=sl,
                take_profit=tp,
                spread_pct=snap.spread_pct,
                funding_rate=snap.funding_rate,
                macro_event_override=False,
            )
            if verdict.approved:
                entry_fill = cur.close * (1.0 + slippage_pct)
                exit_fill = bars[min(i + max_hold_bars, len(bars) - 1)].close
                exit_reason = "TIME_EXIT"
                exit_idx = min(i + max_hold_bars, len(bars) - 1)

                # Bar-by-bar SL/TP check (conservative: check SL before TP on same bar)
                for j in range(i + 1, min(i + max_hold_bars + 1, len(bars))):
                    b = bars[j]
                    if b.low <= sl:
                        exit_fill = sl * (1.0 - slippage_pct)
                        exit_reason = "STOP_LOSS"
                        exit_idx = j
                        break
                    if b.high >= tp:
                        exit_fill = tp * (1.0 - slippage_pct)
                        exit_reason = "TAKE_PROFIT"
                        exit_idx = j
                        break

                gross_ret = (exit_fill - entry_fill) / entry_fill
                round_trip_fees = 2.0 * fee_pct_per_side
                net_pnl_pct = round((gross_ret - round_trip_fees) * 100.0, 3)

                is_oos = i >= split_idx
                all_returns.append(net_pnl_pct)
                if is_oos:
                    oos_returns.append(net_pnl_pct)

                trades.append(
                    {
                        "entry_ts": cur.timestamp,
                        "entry_price": round(entry_fill, 2),
                        "exit_price": round(exit_fill, 2),
                        "exit_reason": exit_reason,
                        "pnl_pct": net_pnl_pct,
                        "split": "OOS" if is_oos else "IS",
                    }
                )
                i = exit_idx + 1
                continue
        i += 1

    return {
        "symbol": symbol,
        "trades_simulated": len(trades),
        "oos_trades": len(oos_returns),
        "fee_model": f"{fee_pct_per_side*100:.2f}%/side + {slippage_pct*100:.2f}% slip",
        "metrics": compute_performance_report(all_returns),
        "oos_metrics": compute_performance_report(oos_returns),
        "profit_factor": _profit_factor(all_returns),
        "expectancy_pct": _expectancy(all_returns),
        "oos_profit_factor": _profit_factor(oos_returns),
        "oos_expectancy_pct": _expectancy(oos_returns),
        "trades": trades[-25:],
    }
