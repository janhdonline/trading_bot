from __future__ import annotations

import random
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


def _max_consecutive_losses(returns_pct: list[float]) -> int:
    best = 0
    cur = 0
    for r in returns_pct:
        if r < 0:
            cur += 1
            best = max(best, cur)
        else:
            cur = 0
    return best


def monte_carlo_drawdown_p95(
    returns_pct: list[float],
    iterations: int = 500,
    seed: int = 42,
) -> tuple[float, float]:
    """Bootstrap trade returns to estimate 95th-percentile max drawdown & risk of >=10% drop."""
    if len(returns_pct) < 3:
        return 0.0, 0.0
    rng = random.Random(seed)
    n = len(returns_pct)
    max_dds: list[float] = []
    ruin_hits = 0
    for _ in range(iterations):
        eq = 1.0
        peak = 1.0
        worst_dd = 0.0
        for _step in range(n):
            r = rng.choice(returns_pct) / 100.0
            eq *= max(0.01, 1.0 + r)
            peak = max(peak, eq)
            dd = (eq - peak) / peak
            if dd < worst_dd:
                worst_dd = dd
        dd_pct = worst_dd * 100.0
        max_dds.append(dd_pct)
        if dd_pct <= -10.0:
            ruin_hits += 1
    max_dds.sort()  # most negative first
    idx_p95 = max(0, int(0.05 * len(max_dds)))
    return round(max_dds[idx_p95], 2), round((ruin_hits / iterations) * 100.0, 2)


async def run_backtest(
    symbol: str,
    bars: list[OHLCVBar],
    equity_usd: float = 10000.0,
    max_hold_bars: int = 12,
    fee_pct_per_side: float = 0.0006,  # 0.06% taker fee
    slippage_pct: float = 0.0003,  # 0.03% slippage per side
    oos_split_ratio: float = 0.35,
    data_source: str = "live_bars",
) -> dict[str, Any]:
    """Walk-forward fee & slippage-aware SL/TP backtest + Equity Curve + 500x Monte Carlo."""
    if len(bars) < 40:
        empty = compute_performance_report([])
        return {
            "symbol": symbol,
            "data_source": data_source,
            "bars_tested": len(bars),
            "trades_simulated": 0,
            "oos_trades": 0,
            "fee_model": f"{fee_pct_per_side*100:.2f}%/side + {slippage_pct*100:.2f}% slip",
            "metrics": empty,
            "oos_metrics": empty,
            "profit_factor": 0.0,
            "expectancy_pct": 0.0,
            "oos_profit_factor": 0.0,
            "oos_expectancy_pct": 0.0,
            "monte_carlo_p95_dd_pct": 0.0,
            "risk_of_10pct_dd_pct": 0.0,
            "max_consecutive_losses": 0,
            "equity_curve": [],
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
    cur_equity = float(equity_usd)
    equity_curve: list[dict[str, float]] = [
        {"time": int(bars[30].timestamp // 1000), "value": round(cur_equity, 2)}
    ]

    i = 30
    while i < len(bars) - 2:
        # Strict zero-lookahead sliding window (max 120 bars for speed on 1500+ bar runs)
        start_idx = max(0, i - 119)
        window = bars[start_idx : i + 1]
        cur = window[-1]
        # Zero-lookahead higher-timeframe proxy: 4h trend from past 1h bars (every 4th bar)
        htf_bars = window[::4]
        htf_bullish = True
        if len(htf_bars) >= 12:
            htf_ma = sum(b.close for b in htf_bars[-12:]) / 12.0
            htf_bullish = cur.close >= htf_ma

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

        rsi = float(ta_sig.metrics.get("rsi", 50.0))
        adx = float(ta_sig.metrics.get("adx", 20.0))
        er = float(reg_sig.metrics.get("efficiency_ratio", 0.0))

        # High-selectivity filter: HTF trend + bullish TA + non-overbought RSI + trend quality
        if (
            htf_bullish
            and ta_sig.bias == "BULLISH"
            and 42.0 <= rsi <= 68.0
            and adx >= 20.0
            and er >= 0.28
            and ms_sig.metrics.get("rr_ratio", 0.0) >= 2.0
        ):
            sl = float(ms_sig.metrics.get("stop_loss", cur.close * 0.98))
            tp1 = float(ms_sig.metrics.get("resistance", cur.close * 1.04))
            tp2 = cur.close + abs(tp1 - cur.close) * 1.5
            verdict = risk_engine.evaluate(
                equity_usd=cur_equity,
                entry_price=cur.close,
                stop_loss=sl,
                take_profit=tp1,
                spread_pct=snap.spread_pct,
                funding_rate=snap.funding_rate,
                macro_event_override=False,
            )
            if verdict.approved:
                entry_fill = cur.close * (1.0 + slippage_pct)
                hold_lim = max(max_hold_bars, 24)
                exit_idx = min(i + hold_lim, len(bars) - 1)
                exit_fill = bars[exit_idx].close
                exit_reason = "TIME_EXIT"
                active_sl = sl
                tp1_booked_ret = 0.0
                tp1_hit = False

                for j in range(i + 1, min(i + hold_lim + 1, len(bars))):
                    b = bars[j]
                    if b.low <= active_sl:
                        exit_fill = active_sl * (1.0 - slippage_pct)
                        exit_reason = "BREAKEVEN" if tp1_hit else "STOP_LOSS"
                        exit_idx = j
                        break
                    if not tp1_hit and b.high >= tp1:
                        tp1_hit = True
                        tp1_fill = tp1 * (1.0 - slippage_pct)
                        tp1_booked_ret = 0.5 * (
                            (tp1_fill - entry_fill) / entry_fill - 2.0 * fee_pct_per_side
                        )
                        active_sl = entry_fill  # Risk-free runner after TP1
                        continue
                    if tp1_hit and b.high >= tp2:
                        exit_fill = tp2 * (1.0 - slippage_pct)
                        exit_reason = "TP2_FULL"
                        exit_idx = j
                        break

                rem_weight = 0.5 if tp1_hit else 1.0
                rem_ret = rem_weight * (
                    (exit_fill - entry_fill) / entry_fill - 2.0 * fee_pct_per_side
                )
                net_trade_ret = tp1_booked_ret + rem_ret
                pnl_usd = verdict.position_size_usd * net_trade_ret
                equity_ret_pct = round((pnl_usd / cur_equity) * 100.0, 3) if cur_equity > 0 else 0.0
                cur_equity = max(1.0, cur_equity + pnl_usd)

                is_oos = i >= split_idx
                all_returns.append(equity_ret_pct)
                if is_oos:
                    oos_returns.append(equity_ret_pct)

                equity_curve.append(
                    {
                        "time": int(bars[exit_idx].timestamp // 1000),
                        "value": round(cur_equity, 2),
                    }
                )
                trades.append(
                    {
                        "entry_ts": cur.timestamp,
                        "entry_price": round(entry_fill, 4),
                        "exit_price": round(exit_fill, 4),
                        "exit_reason": exit_reason,
                        "pnl_pct": equity_ret_pct,
                        "pnl_usd": round(pnl_usd, 2),
                        "split": "OOS" if is_oos else "IS",
                    }
                )
                i = exit_idx + 1
                continue
        i += 1

    mc_p95_dd, risk_10dd = monte_carlo_drawdown_p95(all_returns, iterations=500)

    return {
        "symbol": symbol,
        "data_source": data_source,
        "bars_tested": len(bars),
        "trades_simulated": len(trades),
        "oos_trades": len(oos_returns),
        "ending_equity_usd": round(cur_equity, 2),
        "fee_model": f"{fee_pct_per_side*100:.2f}%/side + {slippage_pct*100:.2f}% slip",
        "metrics": compute_performance_report(all_returns),
        "oos_metrics": compute_performance_report(oos_returns),
        "profit_factor": _profit_factor(all_returns),
        "expectancy_pct": _expectancy(all_returns),
        "oos_profit_factor": _profit_factor(oos_returns),
        "oos_expectancy_pct": _expectancy(oos_returns),
        "monte_carlo_p95_dd_pct": mc_p95_dd,
        "risk_of_10pct_dd_pct": risk_10dd,
        "max_consecutive_losses": _max_consecutive_losses(all_returns),
        "equity_curve": equity_curve,
        "trades": trades[-30:],
    }
