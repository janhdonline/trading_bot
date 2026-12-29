from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any

from core.schemas import OHLCVBar


def validate_ohlcv_bars(bars: list[OHLCVBar]) -> list[OHLCVBar]:
    """Sanitize, deduplicate, and sort OHLCV bars to prevent corrupt chart/TA inputs."""
    by_ts: dict[int, OHLCVBar] = {}
    for b in bars:
        if (
            b.timestamp <= 0
            or b.open <= 0
            or b.high <= 0
            or b.low <= 0
            or b.close <= 0
            or not all(
                math.isfinite(v) for v in (b.open, b.high, b.low, b.close, b.volume)
            )
        ):
            continue
        hi = max(b.high, b.open, b.close)
        lo = min(b.low, b.open, b.close)
        vol = max(0.0, b.volume)
        by_ts[b.timestamp] = OHLCVBar(
            timestamp=b.timestamp,
            open=b.open,
            high=hi,
            low=lo,
            close=b.close,
            volume=vol,
        )
    return [by_ts[t] for t in sorted(by_ts.keys())]


def compute_ema_values(closes: list[float], length: int) -> list[float]:
    """Compute standard TradingView/SMA-seeded EMA values matching pandas_ta."""
    n = len(closes)
    if n == 0:
        return []
    if length <= 1 or n < length:
        k = 2.0 / (max(length, 1) + 1.0)
        out = [closes[0]]
        for c in closes[1:]:
            out.append(c * k + out[-1] * (1.0 - k))
        return out
    k = 2.0 / (length + 1.0)
    sma = sum(closes[:length]) / float(length)
    out = [closes[0]] * (length - 1) + [sma]
    # Backfill initial warmup smoothly for continuous plotting
    for i in range(1, length - 1):
        out[i] = sum(closes[: i + 1]) / float(i + 1)
    for c in closes[length:]:
        out.append(c * k + out[-1] * (1.0 - k))
    return out


def compute_daily_session_vwap(bars: list[OHLCVBar]) -> list[dict[str, float]]:
    """Compute institutional Daily Session VWAP resetting cleanly at 00:00 UTC."""
    if not bars:
        return []
    out: list[dict[str, float]] = []
    cur_day: tuple[int, int, int] | None = None
    cum_pv = 0.0
    cum_vol = 0.0
    for b in bars:
        sec = int(b.timestamp // 1000)
        dt = datetime.fromtimestamp(sec, tz=timezone.utc)
        day_key = (dt.year, dt.month, dt.day)
        if day_key != cur_day:
            cur_day = day_key
            cum_pv = 0.0
            cum_vol = 0.0
        tp = (b.high + b.low + b.close) / 3.0
        cum_pv += tp * b.volume
        cum_vol += b.volume
        vw = cum_pv / cum_vol if cum_vol > 0 else b.close
        out.append({"time": sec, "value": round(vw, 4)})
    return out


def compute_bollinger_bands(
    bars: list[OHLCVBar], length: int = 20, std_mult: float = 2.0
) -> tuple[list[dict[str, float]], list[dict[str, float]]]:
    """Compute Bollinger Bands (20, 2.0 sigma) upper and lower series."""
    if len(bars) < length:
        return [], []
    closes = [b.close for b in bars]
    upper: list[dict[str, float]] = []
    lower: list[dict[str, float]] = []
    for i in range(length - 1, len(bars)):
        window = closes[i - length + 1 : i + 1]
        mean = sum(window) / float(length)
        var = sum((x - mean) ** 2 for x in window) / float(length)
        sd = math.sqrt(max(0.0, var))
        t = int(bars[i].timestamp // 1000)
        upper.append({"time": t, "value": round(mean + std_mult * sd, 4)})
        lower.append({"time": t, "value": round(max(0.0, mean - std_mult * sd), 4)})
    return upper, lower


def compute_wilder_rsi(bars: list[OHLCVBar], length: int = 14) -> list[dict[str, float]]:
    """Compute Wilder-smoothed RSI(14) bounded strictly in [0, 100]."""
    if len(bars) <= length:
        return []
    closes = [b.close for b in bars]
    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gains.append(max(diff, 0.0))
        losses.append(max(-diff, 0.0))

    avg_gain = sum(gains[:length]) / float(length)
    avg_loss = sum(losses[:length]) / float(length)
    out: list[dict[str, float]] = []

    def _rsi(ag: float, al: float) -> float:
        if al <= 1e-12:
            return 100.0 if ag > 0 else 50.0
        rs = ag / al
        return round(max(0.0, min(100.0, 100.0 - (100.0 / (1.0 + rs)))), 2)

    out.append({"time": int(bars[length].timestamp // 1000), "value": _rsi(avg_gain, avg_loss)})
    for idx in range(length, len(gains)):
        avg_gain = (avg_gain * (length - 1) + gains[idx]) / float(length)
        avg_loss = (avg_loss * (length - 1) + losses[idx]) / float(length)
        bar_idx = idx + 1
        out.append(
            {"time": int(bars[bar_idx].timestamp // 1000), "value": _rsi(avg_gain, avg_loss)}
        )
    return out


def compute_macd(
    bars: list[OHLCVBar], fast: int = 12, slow: int = 26, signal: int = 9
) -> dict[str, list[dict[str, Any]]]:
    """Compute standard MACD(12, 26, 9) line, signal, and colored histogram."""
    if len(bars) < slow + signal:
        return {"line": [], "signal": [], "hist": []}
    closes = [b.close for b in bars]
    ema_f = compute_ema_values(closes, fast)
    ema_s = compute_ema_values(closes, slow)
    macd_vals = [ema_f[i] - ema_s[i] for i in range(len(bars))]
    sig_vals = compute_ema_values(macd_vals[slow - 1 :], signal)
    pad = [0.0] * (slow - 1) + sig_vals

    line_out: list[dict[str, Any]] = []
    sig_out: list[dict[str, Any]] = []
    hist_out: list[dict[str, Any]] = []
    start = slow + signal - 2
    for i in range(start, len(bars)):
        t = int(bars[i].timestamp // 1000)
        mv = round(macd_vals[i], 5)
        sv = round(pad[i], 5)
        hv = round(mv - sv, 5)
        line_out.append({"time": t, "value": mv})
        sig_out.append({"time": t, "value": sv})
        hist_out.append(
            {
                "time": t,
                "value": hv,
                "color": "rgba(34, 197, 94, 0.55)" if hv >= 0 else "rgba(239, 68, 68, 0.55)",
            }
        )
    return {"line": line_out, "signal": sig_out, "hist": hist_out}


def detect_sr_and_signal_markers(
    bars: list[OHLCVBar],
) -> tuple[dict[str, float], list[dict[str, Any]]]:
    """Detect recent swing Support/Resistance/Pivot and historical S+/Sweep markers."""
    if len(bars) < 25:
        return {"support": 0.0, "resistance": 0.0, "pivot": 0.0}, []

    recent = bars[-24:]
    support = round(min(b.low for b in recent[:-1]), 4)
    resistance = round(max(b.high for b in recent[:-1]), 4)
    last = recent[-1]
    pivot = round((resistance + support + last.close) / 3.0, 4)
    sr_levels = {"support": support, "resistance": resistance, "pivot": pivot}

    closes = [b.close for b in bars]
    ema200 = compute_ema_values(closes, 200 if len(bars) >= 200 else 50)
    rsi_series = compute_wilder_rsi(bars, 14)
    rsi_by_t = {int(r["time"]): float(r["value"]) for r in rsi_series}

    markers: list[dict[str, Any]] = []
    start_i = max(22, len(bars) - 90)
    last_marker_i = -10
    for i in range(start_i, len(bars)):
        if i - last_marker_i < 6:
            continue
        b = bars[i]
        prev = bars[i - 1]
        t = int(b.timestamp // 1000)
        prior_win = bars[i - 18 : i - 1]
        if not prior_win:
            continue
        sw_low = min(x.low for x in prior_win)
        sw_high = max(x.high for x in prior_win)
        vol_ma = sum(x.volume for x in bars[i - 20 : i]) / 20.0
        vol_ok = b.volume >= vol_ma * 1.10 if vol_ma > 0 else True
        recent_rsis = [
            rsi_by_t.get(int(bars[k].timestamp // 1000), 50.0) for k in range(max(0, i - 3), i)
        ]
        min_rsi = min(recent_rsis) if recent_rsis else 50.0
        max_rsi = max(recent_rsis) if recent_rsis else 50.0

        s_plus_bull = (
            b.close > ema200[i]
            and min_rsi < 38.0
            and b.close > b.open
            and b.close > prev.high
            and vol_ok
        )
        s_plus_bear = (
            b.close < ema200[i]
            and max_rsi > 62.0
            and b.close < b.open
            and b.close < prev.low
            and vol_ok
        )
        sweep_bull = b.low < sw_low and b.close > sw_low and b.close > b.open
        sweep_bear = b.high > sw_high and b.close < sw_high and b.close < b.open

        if s_plus_bull:
            markers.append(
                {
                    "time": t,
                    "position": "belowBar",
                    "color": "#f59e0b",
                    "shape": "arrowUp",
                    "text": "S+ LONG",
                }
            )
            last_marker_i = i
        elif s_plus_bear:
            markers.append(
                {
                    "time": t,
                    "position": "aboveBar",
                    "color": "#ef4444",
                    "shape": "arrowDown",
                    "text": "S+ SHORT",
                }
            )
            last_marker_i = i
        elif sweep_bull:
            markers.append(
                {
                    "time": t,
                    "position": "belowBar",
                    "color": "#22c55e",
                    "shape": "arrowUp",
                    "text": "SWEEP",
                }
            )
            last_marker_i = i
        elif sweep_bear:
            markers.append(
                {
                    "time": t,
                    "position": "aboveBar",
                    "color": "#f97316",
                    "shape": "arrowDown",
                    "text": "SWEEP",
                }
            )
            last_marker_i = i

    return sr_levels, markers[-8:]


def compute_volume_profile(
    bars: list[OHLCVBar], bins: int = 24, value_area_pct: float = 0.70
) -> dict[str, float]:
    """Compute 24-bin Volume Profile (POC, VAH, VAL) enclosing 70% value area."""
    window = bars[-120:] if len(bars) > 120 else bars
    if not window or bins <= 0:
        return {}
    min_low = min(b.low for b in window)
    max_high = max(b.high for b in window)
    if max_high <= min_low or max_high <= 0:
        mid = round(window[-1].close, 4)
        return {"poc": mid, "vah": mid, "val": mid}

    bin_w = (max_high - min_low) / float(bins)
    vol_bins = [0.0] * bins
    for b in window:
        v = max(0.0, float(b.volume))
        if v <= 0:
            continue
        b_lo = max(min_low, b.low)
        b_hi = min(max_high, b.high)
        if b_hi <= b_lo + 1e-12:
            idx = min(bins - 1, max(0, int((b_lo - min_low) / bin_w)))
            vol_bins[idx] += v
            continue
        span = b_hi - b_lo
        i0 = min(bins - 1, max(0, int((b_lo - min_low) / bin_w)))
        i1 = min(bins - 1, max(0, int((b_hi - min_low) / bin_w)))
        for k in range(i0, i1 + 1):
            edge_lo = min_low + k * bin_w
            edge_hi = edge_lo + bin_w
            overlap = max(0.0, min(b_hi, edge_hi) - max(b_lo, edge_lo))
            vol_bins[k] += v * (overlap / span)

    total_vol = sum(vol_bins)
    if total_vol <= 0:
        mid = round((min_low + max_high) / 2.0, 4)
        return {"poc": mid, "vah": mid, "val": mid}

    poc_idx = max(range(bins), key=lambda i: vol_bins[i])
    poc = min_low + (poc_idx + 0.5) * bin_w

    lo_idx = poc_idx
    hi_idx = poc_idx
    acc_vol = vol_bins[poc_idx]
    target_vol = total_vol * max(0.05, min(1.0, value_area_pct))
    while acc_vol < target_vol and (lo_idx > 0 or hi_idx < bins - 1):
        up_vol = vol_bins[hi_idx + 1] if hi_idx + 1 < bins else -1.0
        dn_vol = vol_bins[lo_idx - 1] if lo_idx - 1 >= 0 else -1.0
        if up_vol >= dn_vol:
            hi_idx += 1
            acc_vol += vol_bins[hi_idx]
        else:
            lo_idx -= 1
            acc_vol += vol_bins[lo_idx]

    val = min_low + lo_idx * bin_w
    vah = min_low + (hi_idx + 1) * bin_w
    return {
        "poc": round(poc, 4),
        "vah": round(max(vah, poc), 4),
        "val": round(min(val, poc), 4),
    }


def detect_fvg_zones(bars: list[OHLCVBar], lookback: int = 48) -> list[dict[str, Any]]:
    """Detect unmitigated 3-candle Bullish and Bearish Fair Value Gaps (FVG)."""
    window = bars[-lookback:] if len(bars) > lookback else bars
    if len(window) < 3:
        return []
    cur_px = window[-1].close
    zones: list[dict[str, Any]] = []
    for i in range(2, len(window)):
        b_prev2 = window[i - 2]
        b_cur = window[i]
        if b_prev2.high < b_cur.low:
            bottom = b_prev2.high
            top = b_cur.low
            mid = (top + bottom) / 2.0
            if all(window[k].low > mid for k in range(i + 1, len(window))):
                zones.append(
                    {
                        "type": "BULL",
                        "bottom": round(bottom, 4),
                        "top": round(top, 4),
                        "mid": round(mid, 4),
                        "timestamp": int(b_cur.timestamp // 1000),
                    }
                )
        elif b_prev2.low > b_cur.high:
            top = b_prev2.low
            bottom = b_cur.high
            mid = (top + bottom) / 2.0
            if all(window[k].high < mid for k in range(i + 1, len(window))):
                zones.append(
                    {
                        "type": "BEAR",
                        "bottom": round(bottom, 4),
                        "top": round(top, 4),
                        "mid": round(mid, 4),
                        "timestamp": int(b_cur.timestamp // 1000),
                    }
                )
    zones.sort(key=lambda z: abs(float(z["mid"]) - cur_px))
    return zones[:6]


def compute_return_correlation(
    bars_a: list[OHLCVBar], bars_b: list[OHLCVBar], window: int = 72
) -> float:
    """Compute bounded Pearson correlation [-1, 1] of bar-to-bar percentage returns."""
    if bars_a is bars_b and len(bars_a) >= 2:
        return 1.0
    if len(bars_a) < 13 or len(bars_b) < 13:
        return 0.0

    map_a = {b.timestamp: b.close for b in bars_a if b.close > 0}
    map_b = {b.timestamp: b.close for b in bars_b if b.close > 0}
    common_ts = sorted(set(map_a.keys()) & set(map_b.keys()))
    if len(common_ts) >= 13:
        ts_slice = common_ts[-(window + 1) :]
        ca = [map_a[t] for t in ts_slice]
        cb = [map_b[t] for t in ts_slice]
    else:
        m = min(len(bars_a), len(bars_b), window + 1)
        ca = [b.close for b in bars_a[-m:] if b.close > 0]
        cb = [b.close for b in bars_b[-m:] if b.close > 0]
        m2 = min(len(ca), len(cb))
        if m2 < 13:
            return 0.0
        ca, cb = ca[-m2:], cb[-m2:]

    ra = [(ca[i] - ca[i - 1]) / ca[i - 1] for i in range(1, len(ca))]
    rb = [(cb[i] - cb[i - 1]) / cb[i - 1] for i in range(1, len(cb))]
    if len(ra) < 12:
        return 0.0
    mean_a = sum(ra) / len(ra)
    mean_b = sum(rb) / len(rb)
    cov = sum((ra[i] - mean_a) * (rb[i] - mean_b) for i in range(len(ra)))
    var_a = sum((x - mean_a) ** 2 for x in ra)
    var_b = sum((x - mean_b) ** 2 for x in rb)
    if var_a <= 1e-18 or var_b <= 1e-18:
        return 0.0
    r = cov / math.sqrt(var_a * var_b)
    return round(max(-1.0, min(1.0, r)), 4)


def compute_sparkline(bars: list[OHLCVBar], points: int = 24) -> list[float]:
    """Return last N closing prices for inline scanner sparklines."""
    if not bars:
        return []
    tail = bars[-points:]
    return [round(b.close, 4) for b in tail]


def compute_chart_indicators(bars: list[OHLCVBar]) -> dict[str, Any]:
    """Compute full TradingView-parity indicator bundle for Lightweight Charts v5."""
    clean = validate_ohlcv_bars(bars)
    if not clean:
        return {
            "ema20": [],
            "ema50": [],
            "ema200": [],
            "bb_upper": [],
            "bb_lower": [],
            "vwap": [],
            "rsi14": [],
            "macd": {"line": [], "signal": [], "hist": []},
            "sr_levels": {"support": 0.0, "resistance": 0.0, "pivot": 0.0},
            "signal_markers": [],
            "volume_profile": {},
            "fvg_zones": [],
        }

    closes = [b.close for b in clean]
    times = [int(b.timestamp // 1000) for b in clean]
    e20 = compute_ema_values(closes, 20)
    e50 = compute_ema_values(closes, 50)
    e200 = compute_ema_values(closes, 200) if len(clean) >= 60 else []
    bb_up, bb_lo = compute_bollinger_bands(clean, 20, 2.0)
    vwap = compute_daily_session_vwap(clean)
    rsi14 = compute_wilder_rsi(clean, 14)
    macd = compute_macd(clean, 12, 26, 9)
    sr_levels, markers = detect_sr_and_signal_markers(clean)
    vp = compute_volume_profile(clean)
    fvgs = detect_fvg_zones(clean)

    return {
        "ema20": [{"time": times[i], "value": round(e20[i], 4)} for i in range(len(clean))],
        "ema50": [{"time": times[i], "value": round(e50[i], 4)} for i in range(len(clean))],
        "ema200": (
            [{"time": times[i], "value": round(e200[i], 4)} for i in range(len(clean))]
            if e200
            else []
        ),
        "bb_upper": bb_up,
        "bb_lower": bb_lo,
        "vwap": vwap,
        "rsi14": rsi14,
        "macd": macd,
        "sr_levels": sr_levels,
        "signal_markers": markers,
        "volume_profile": vp,
        "fvg_zones": fvgs,
    }
