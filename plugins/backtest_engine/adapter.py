from __future__ import annotations

import random
from typing import Any, Literal

import pandas as pd
import pandas_ta_classic as ta

from core.risk_engine import RiskEngine
from core.schemas import OHLCVBar
from plugins.quantstats_report.adapter import compute_performance_report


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


def _side_summary(returns_pct: list[float]) -> dict[str, Any]:
    if not returns_pct:
        return {
            "trades": 0,
            "win_rate_pct": 0.0,
            "profit_factor": 0.0,
            "expectancy_pct": 0.0,
        }
    wins = sum(1 for r in returns_pct if r > 0)
    return {
        "trades": len(returns_pct),
        "win_rate_pct": round((wins / len(returns_pct)) * 100.0, 2),
        "profit_factor": _profit_factor(returns_pct),
        "expectancy_pct": _expectancy(returns_pct),
    }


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
    max_hold_bars: int = 48,
    fee_pct_per_side: float = 0.0006,  # 0.06% taker fee
    slippage_pct: float = 0.0003,  # 0.03% slippage per side
    oos_split_ratio: float = 0.35,
    data_source: str = "live_bars",
    bidirectional: bool = True,
    strategy: Literal["s_plus_ultra", "sniper_sweep", "trend_momentum"] = "trend_momentum",
    btc_bars: list[OHLCVBar] | None = None,
) -> dict[str, Any]:
    """Bidirectional walk-forward backtest (S+ ULTRA v7.0, Sniper v6.0, Trend v5.0)."""
    if len(bars) < 40:
        empty = compute_performance_report([])
        return {
            "symbol": symbol,
            "data_source": data_source,
            "strategy": strategy,
            "mode": "BIDIRECTIONAL" if bidirectional else "LONG_ONLY",
            "bars_tested": len(bars),
            "trades_simulated": 0,
            "oos_trades": 0,
            "ending_equity_usd": round(equity_usd, 2),
            "fee_model": f"{fee_pct_per_side*100:.2f}%/side + {slippage_pct*100:.2f}% slip",
            "metrics": empty,
            "oos_metrics": empty,
            "profit_factor": 0.0,
            "expectancy_pct": 0.0,
            "oos_profit_factor": 0.0,
            "oos_expectancy_pct": 0.0,
            "long_stats": _side_summary([]),
            "short_stats": _side_summary([]),
            "monte_carlo_p95_dd_pct": 0.0,
            "risk_of_10pct_dd_pct": 0.0,
            "max_consecutive_losses": 0,
            "equity_curve": [],
            "trades": [],
        }

    # Strictly causal indicator precomputation (index i depends ONLY on bars 0..i)
    df = pd.DataFrame([b.model_dump() for b in bars])
    ema20_s = ta.ema(df["close"], length=20)
    ema50_s = ta.ema(df["close"], length=50) if len(df) >= 50 else ema20_s
    ema200_s = ta.ema(df["close"], length=200) if len(df) >= 200 else ema50_s
    rsi_s = ta.rsi(df["close"], length=14)
    atr_s = ta.atr(df["high"], df["low"], df["close"], length=14)
    adx_df = ta.adx(df["high"], df["low"], df["close"], length=14)
    htf_ma_s = df["close"].rolling(window=48, min_periods=20).mean()
    vol_ma20_s = df["volume"].rolling(window=20, min_periods=5).mean()

    btc_bull_map: dict[int, bool] = {}
    if btc_bars and len(btc_bars) >= 200 and symbol != "BTC/USDT":
        bdf = pd.DataFrame([b.model_dump() for b in btc_bars])
        b_e200 = ta.ema(bdf["close"], length=200)
        for idx_b, ts_b in enumerate(bdf["timestamp"]):
            if pd.notna(b_e200.iloc[idx_b]):
                btc_bull_map[int(ts_b)] = float(bdf["close"].iloc[idx_b]) > float(
                    b_e200.iloc[idx_b]
                )

    closes = df["close"].tolist()
    highs = df["high"].tolist()
    lows = df["low"].tolist()
    opens = df["open"].tolist()
    vols = df["volume"].tolist()
    ema20_arr = [float(v) if pd.notna(v) else closes[idx] for idx, v in enumerate(ema20_s)]
    ema50_arr = [float(v) if pd.notna(v) else closes[idx] for idx, v in enumerate(ema50_s)]
    ema200_arr = [float(v) if pd.notna(v) else ema50_arr[idx] for idx, v in enumerate(ema200_s)]
    rsi_arr = [float(v) if pd.notna(v) else 50.0 for v in rsi_s]
    atr_arr = [
        float(v) if pd.notna(v) else closes[idx] * 0.01 for idx, v in enumerate(atr_s)
    ]
    adx_col = adx_df["ADX_14"] if adx_df is not None and "ADX_14" in adx_df else None
    adx_arr = [
        float(adx_col.iloc[idx]) if adx_col is not None and pd.notna(adx_col.iloc[idx]) else 20.0
        for idx in range(len(bars))
    ]
    htf_arr = [float(v) if pd.notna(v) else closes[idx] for idx, v in enumerate(htf_ma_s)]
    vol_ma_arr = [
        float(v) if pd.notna(v) and float(v) > 0 else max(vols[idx], 1.0)
        for idx, v in enumerate(vol_ma20_s)
    ]

    risk_engine = RiskEngine()
    split_idx = max(35, int(len(bars) * (1.0 - oos_split_ratio)))
    all_returns: list[float] = []
    oos_returns: list[float] = []
    long_returns: list[float] = []
    short_returns: list[float] = []
    trades: list[dict[str, Any]] = []
    cur_equity = float(equity_usd)
    start_bar = 210 if (strategy in ("s_plus_ultra", "sniper_sweep") and len(bars) > 250) else 30
    equity_curve: list[dict[str, float]] = [
        {"time": int(bars[start_bar].timestamp // 1000), "value": round(cur_equity, 2)}
    ]

    i = start_bar
    while i < len(bars) - 2:
        cur = bars[i]
        close = closes[i]
        open_px = opens[i]
        ema20 = ema20_arr[i]
        ema50 = ema50_arr[i]
        ema200 = ema200_arr[i]
        rsi = rsi_arr[i]
        prev_rsi = rsi_arr[i - 1]
        atr = max(atr_arr[i], close * 0.004)
        adx = adx_arr[i]
        htf_ma = htf_arr[i]
        vol_ratio = vols[i] / max(vol_ma_arr[i], 1e-6)
        btc_is_bull = btc_bull_map.get(int(cur.timestamp))

        signal_side: Literal["LONG", "SHORT"] | None = None
        if strategy == "s_plus_ultra":
            # v9.2 S+ ULTRA: Calibrated EMA20/50 Trend Pullback OR RSI<32 Capitulation Reclaim
            btc_long_ok = btc_is_bull is None or btc_is_bull is True
            btc_short_ok = btc_is_bull is None or btc_is_bull is False
            long_pullback = (
                close > ema50
                and ema20 > ema50
                and prev_rsi < 48.0
                and close > open_px
                and close > opens[i - 1]
                and vol_ratio >= 1.0
                and adx >= 14.0
                and btc_long_ok
            )
            long_reclaim = (
                prev_rsi < 32.0
                and close > open_px
                and close > highs[i - 1]
                and vol_ratio >= 1.10
            )
            short_pullback = (
                bidirectional
                and close < ema50
                and ema20 < ema50
                and prev_rsi > 52.0
                and close < open_px
                and close < opens[i - 1]
                and vol_ratio >= 1.0
                and adx >= 14.0
                and btc_short_ok
            )
            short_reclaim = (
                bidirectional
                and prev_rsi > 68.0
                and close < open_px
                and close < lows[i - 1]
                and vol_ratio >= 1.10
            )
            if long_pullback or long_reclaim:
                signal_side = "LONG"
            elif short_pullback or short_reclaim:
                signal_side = "SHORT"
        elif strategy == "sniper_sweep":
            # v6.0 Sniper Liquidity-Sweep Pullback: Macro EMA200 + Panic RSI Sweep + Engulfing Close
            if close > ema200 and prev_rsi < 36.0 and close > open_px and close > highs[i - 1]:
                signal_side = "LONG"
            elif (
                bidirectional
                and close < ema200
                and prev_rsi > 64.0
                and close < open_px
                and close < lows[i - 1]
            ):
                signal_side = "SHORT"
        else:
            # v5.0 Trend Momentum baseline
            w_closes = closes[i - 19 : i + 1]
            path_len = sum(abs(w_closes[k] - w_closes[k - 1]) for k in range(1, len(w_closes)))
            er = abs(w_closes[-1] - w_closes[0]) / path_len if path_len > 0 else 0.0
            macro_bull = close > ema200 and ema50 >= ema200
            macro_bear = close < ema200 and ema50 <= ema200
            if (
                macro_bull
                and close >= htf_ma
                and close > ema20 >= ema50
                and 45.0 <= rsi <= 68.0
                and adx >= 24.0
                and er >= 0.30
            ):
                signal_side = "LONG"
            elif (
                bidirectional
                and macro_bear
                and close <= htf_ma
                and close < ema20 <= ema50
                and 32.0 <= rsi <= 55.0
                and adx >= 24.0
                and er >= 0.30
            ):
                signal_side = "SHORT"

        if signal_side is not None:
            is_short = signal_side == "SHORT"
            if strategy == "s_plus_ultra":
                risk_dist = max(2.4 * atr, close * 0.008)
                if is_short:
                    sl = close + risk_dist
                    tp1 = max(close * 0.1, close - 1.0 * risk_dist)
                    tp2 = max(close * 0.1, close - 2.5 * risk_dist)
                else:
                    sl = close - risk_dist
                    tp1 = close + 1.0 * risk_dist
                    tp2 = close + 2.5 * risk_dist
                risk_tp_check = tp2  # 2.5R runner satisfies RiskEngine >= 2.0R
            elif strategy == "sniper_sweep":
                risk_dist = max(2.2 * atr, close * 0.005)
                if is_short:
                    sl = close + risk_dist
                    tp1 = max(close * 0.1, close - 1.5 * risk_dist)
                    tp2 = max(close * 0.1, close - 2.5 * risk_dist)
                else:
                    sl = close - risk_dist
                    tp1 = close + 1.5 * risk_dist
                    tp2 = close + 2.5 * risk_dist
                risk_tp_check = tp2  # 2.5R overall plan target satisfies RiskEngine >= 2.0R
            else:
                prior_high = max(highs[i - 19 : i - 1])
                prior_low = min(lows[i - 19 : i - 1])
                if is_short:
                    struct_sl = max(prior_high, cur.high) * 1.002
                    sl = max(struct_sl, close + 1.8 * atr)
                    if (sl - close) / close > 0.05:
                        sl = close + 1.8 * atr
                    risk_dist = max(sl - close, close * 0.005)
                    tp1 = max(close * 0.1, close - 2.0 * risk_dist)
                    tp2 = max(close * 0.1, close - 3.5 * risk_dist)
                else:
                    struct_sl = min(prior_low, cur.low) * 0.998
                    sl = min(struct_sl, close - 1.8 * atr)
                    if (close - sl) / close > 0.05:
                        sl = close - 1.8 * atr
                    risk_dist = max(close - sl, close * 0.005)
                    tp1 = close + 2.0 * risk_dist
                    tp2 = close + 3.5 * risk_dist
                risk_tp_check = tp1

            verdict = risk_engine.evaluate(
                equity_usd=cur_equity,
                entry_price=close,
                stop_loss=sl,
                take_profit=risk_tp_check,
                spread_pct=0.0002,
                funding_rate=0.0001,
                side=signal_side,
                macro_event_override=False,
            )
            if verdict.approved:
                entry_fill = close * (1.0 - slippage_pct if is_short else 1.0 + slippage_pct)
                hold_lim = max(
                    max_hold_bars,
                    60 if strategy in ("s_plus_ultra", "sniper_sweep") else 48,
                )
                exit_idx = min(i + hold_lim, len(bars) - 1)
                exit_fill = bars[exit_idx].close
                exit_reason = "TIME_EXIT"
                active_sl = sl
                tp1_booked_ret = 0.0
                tp1_hit = False

                for j in range(i + 1, min(i + hold_lim + 1, len(bars))):
                    b = bars[j]
                    atr_j = max(atr_arr[j], b.close * 0.004)
                    if is_short:
                        if b.high >= active_sl:
                            exit_fill = active_sl * (1.0 + slippage_pct)
                            exit_reason = (
                                "ATR_TRAIL"
                                if (tp1_hit and active_sl < entry_fill)
                                else ("BREAKEVEN" if tp1_hit else "STOP_LOSS")
                            )
                            exit_idx = j
                            break
                        if not tp1_hit and b.low <= tp1:
                            tp1_hit = True
                            tp1_fill = tp1 * (1.0 + slippage_pct)
                            tp1_booked_ret = 0.5 * (
                                (entry_fill - tp1_fill) / entry_fill - 2.0 * fee_pct_per_side
                            )
                            active_sl = entry_fill
                            continue
                        if tp1_hit and b.low <= tp2:
                            exit_fill = tp2 * (1.0 + slippage_pct)
                            exit_reason = "TP2_FULL"
                            exit_idx = j
                            break
                        if tp1_hit and strategy != "sniper_sweep":
                            active_sl = min(active_sl, b.low + 1.5 * atr_j)
                    else:
                        if b.low <= active_sl:
                            exit_fill = active_sl * (1.0 - slippage_pct)
                            exit_reason = (
                                "ATR_TRAIL"
                                if (tp1_hit and active_sl > entry_fill)
                                else ("BREAKEVEN" if tp1_hit else "STOP_LOSS")
                            )
                            exit_idx = j
                            break
                        if not tp1_hit and b.high >= tp1:
                            tp1_hit = True
                            tp1_fill = tp1 * (1.0 - slippage_pct)
                            tp1_booked_ret = 0.5 * (
                                (tp1_fill - entry_fill) / entry_fill - 2.0 * fee_pct_per_side
                            )
                            active_sl = entry_fill
                            continue
                        if tp1_hit and b.high >= tp2:
                            exit_fill = tp2 * (1.0 - slippage_pct)
                            exit_reason = "TP2_FULL"
                            exit_idx = j
                            break
                        if tp1_hit and strategy != "sniper_sweep":
                            active_sl = max(active_sl, b.high - 1.5 * atr_j)

                rem_weight = 0.5 if tp1_hit else 1.0
                raw_rem = (
                    (entry_fill - exit_fill) / entry_fill
                    if is_short
                    else (exit_fill - entry_fill) / entry_fill
                )
                rem_ret = rem_weight * (raw_rem - 2.0 * fee_pct_per_side)
                net_trade_ret = tp1_booked_ret + rem_ret
                pnl_usd = verdict.position_size_usd * net_trade_ret
                equity_ret_pct = round((pnl_usd / cur_equity) * 100.0, 3) if cur_equity > 0 else 0.0
                cur_equity = max(1.0, cur_equity + pnl_usd)

                is_oos = i >= split_idx
                all_returns.append(equity_ret_pct)
                if is_oos:
                    oos_returns.append(equity_ret_pct)
                if is_short:
                    short_returns.append(equity_ret_pct)
                else:
                    long_returns.append(equity_ret_pct)

                equity_curve.append(
                    {
                        "time": int(bars[exit_idx].timestamp // 1000),
                        "value": round(cur_equity, 2),
                    }
                )
                trades.append(
                    {
                        "entry_ts": cur.timestamp,
                        "side": signal_side,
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
        "strategy": strategy,
        "mode": "BIDIRECTIONAL" if bidirectional else "LONG_ONLY",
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
        "long_stats": _side_summary(long_returns),
        "short_stats": _side_summary(short_returns),
        "monte_carlo_p95_dd_pct": mc_p95_dd,
        "risk_of_10pct_dd_pct": risk_10dd,
        "max_consecutive_losses": _max_consecutive_losses(all_returns),
        "equity_curve": equity_curve,
        "trades": trades[-30:],
    }
