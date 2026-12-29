from __future__ import annotations

import pandas as pd
import pandas_ta_classic as ta

from core.indicators import (
    compute_daily_session_vwap,
    compute_volume_profile,
    detect_fvg_zones,
    validate_ohlcv_bars,
)
from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, OHLCVBar, PluginSignal


def _timeframe_bias(bars: list[OHLCVBar]) -> str:
    if len(bars) < 25:
        return "NEUTRAL"
    df = pd.DataFrame([b.model_dump() for b in bars])
    ema20 = ta.ema(df["close"], length=20)
    ema50 = ta.ema(df["close"], length=50) if len(df) >= 50 else ema20
    close = float(df["close"].iloc[-1])
    e20 = float(ema20.iloc[-1]) if ema20 is not None and pd.notna(ema20.iloc[-1]) else close
    e50 = float(ema50.iloc[-1]) if ema50 is not None and pd.notna(ema50.iloc[-1]) else close
    if close > e20 >= e50:
        return "BULLISH"
    if close < e20 <= e50:
        return "BEARISH"
    return "NEUTRAL"


class TAIndicatorsPlugin(BasePlugin):
    module_id = "ta_indicators"

    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        bars = validate_ohlcv_bars(snapshot.ohlcv)
        if len(bars) < 30:
            return PluginSignal(
                module_id=self.module_id,
                score=50.0,
                bias="NEUTRAL",
                confidence=0.1,
                summary="Insufficient OHLCV bars (<30) for TA",
            )

        df = pd.DataFrame([b.model_dump() for b in bars])
        df["ema20"] = ta.ema(df["close"], length=20)
        df["ema50"] = ta.ema(df["close"], length=50) if len(df) >= 50 else df["ema20"]
        df["ema80"] = ta.ema(df["close"], length=80) if len(df) >= 80 else df["ema50"]
        df["ema200"] = ta.ema(df["close"], length=200) if len(df) >= 200 else df["ema50"]
        df["rsi"] = ta.rsi(df["close"], length=14)
        df["atr"] = ta.atr(df["high"], df["low"], df["close"], length=14)
        adx_df = ta.adx(df["high"], df["low"], df["close"], length=14)

        last = df.iloc[-1]
        prev = df.iloc[-2]
        close = float(last["close"])
        open_px = float(last["open"])
        ema20 = float(last["ema20"]) if pd.notna(last["ema20"]) else close
        ema50 = float(last["ema50"]) if pd.notna(last["ema50"]) else close
        ema80 = float(last["ema80"]) if pd.notna(last["ema80"]) else ema50
        ema200 = float(last["ema200"]) if pd.notna(last["ema200"]) else ema50
        rsi = float(last["rsi"]) if pd.notna(last["rsi"]) else 50.0
        prev_rsi = float(prev["rsi"]) if pd.notna(prev["rsi"]) else 50.0
        recent_rsi_min = float(df["rsi"].iloc[-4:-1].min()) if len(df) >= 5 else prev_rsi
        recent_rsi_max = float(df["rsi"].iloc[-4:-1].max()) if len(df) >= 5 else prev_rsi
        atr = float(last["atr"]) if pd.notna(last["atr"]) else close * 0.01
        adx = (
            float(adx_df["ADX_14"].iloc[-1])
            if adx_df is not None and "ADX_14" in adx_df and pd.notna(adx_df["ADX_14"].iloc[-1])
            else 20.0
        )

        # v7.0 S+ ULTRA Plateau Filters: 4H HTF Stack (EMA80/200), 24h Slope & Volume Surge
        vol_ma20 = float(df["volume"].iloc[-20:].mean()) if len(df) >= 20 else float(last["volume"])
        vol_ratio_20 = round(float(last["volume"]) / max(vol_ma20, 1e-6), 2)
        volume_surge_ok = vol_ratio_20 >= 1.10
        lookback = min(24, len(df) - 1)
        ema200_prev = (
            float(df["ema200"].iloc[-1 - lookback])
            if pd.notna(df["ema200"].iloc[-1 - lookback])
            else ema200
        )
        ema200_slope_24h = round((ema200 - ema200_prev) / max(ema200_prev, 1e-6), 6)
        htf_stack_bull = ema80 > ema200 and ema200_slope_24h > 0.0
        htf_stack_bear = ema80 < ema200 and ema200_slope_24h < 0.0

        vwap_series = compute_daily_session_vwap(bars)
        vwap = float(vwap_series[-1]["value"]) if vwap_series else close
        vp = compute_volume_profile(bars)
        fvgs = detect_fvg_zones(bars)
        poc_px = float(vp.get("poc", 0.0))

        # v6.0/v7.0 Sniper Liquidity-Sweep Pullback + FOMO-Chase Guard
        dist_ema20_atr = round(abs(close - ema20) / max(atr, 1e-6), 2)
        fomo_chasing = dist_ema20_atr > 2.0
        macro_ema200_bias = (
            "BULLISH" if close > ema200 else ("BEARISH" if close < ema200 else "NEUTRAL")
        )
        sniper_long_ready = (
            close > ema200
            and recent_rsi_min < 38.0
            and close > open_px
            and close > float(prev["high"])
        )
        sniper_short_ready = (
            close < ema200
            and recent_rsi_max > 62.0
            and close < open_px
            and close < float(prev["low"])
        )
        s_plus_long_ready = sniper_long_ready and htf_stack_bull and volume_surge_ok and adx >= 15.0
        s_plus_short_ready = (
            sniper_short_ready and htf_stack_bear and volume_surge_ok and adx >= 15.0
        )
        if macro_ema200_bias == "BULLISH":
            base_trig = float(prev["high"]) if recent_rsi_min < 40.0 else min(ema20, close * 0.992)
            bull_fvg_mids = [
                float(z["mid"])
                for z in fvgs
                if z["type"] == "BULL"
                and float(z["mid"]) <= close
                and (close - float(z["mid"])) <= 1.5 * atr
            ]
            if recent_rsi_min >= 40.0:
                if bull_fvg_mids:
                    base_trig = max(bull_fvg_mids)
                elif poc_px > 0 and poc_px <= close and (close - poc_px) <= 1.5 * atr:
                    base_trig = poc_px
            trigger_price = round(base_trig, 4)
        elif macro_ema200_bias == "BEARISH":
            base_trig = float(prev["low"]) if recent_rsi_max > 60.0 else max(ema20, close * 1.008)
            bear_fvg_mids = [
                float(z["mid"])
                for z in fvgs
                if z["type"] == "BEAR"
                and float(z["mid"]) >= close
                and (float(z["mid"]) - close) <= 1.5 * atr
            ]
            if recent_rsi_max <= 60.0:
                if bear_fvg_mids:
                    base_trig = min(bear_fvg_mids)
                elif poc_px > 0 and poc_px >= close and (poc_px - close) <= 1.5 * atr:
                    base_trig = poc_px
            trigger_price = round(base_trig, 4)
        else:
            trigger_price = round(
                poc_px if (poc_px > 0 and abs(poc_px - close) <= 1.5 * atr) else ema20, 4
            )
        trigger_distance_pct = round(((trigger_price - close) / max(close, 1e-6)) * 100.0, 2)

        bias_1h = (
            "BULLISH"
            if close > ema20 >= ema50
            else ("BEARISH" if close < ema20 <= ema50 else "NEUTRAL")
        )
        bias_4h = _timeframe_bias(snapshot.ohlcv_4h) if snapshot.ohlcv_4h else bias_1h
        bias_15m = _timeframe_bias(snapshot.ohlcv_15m) if snapshot.ohlcv_15m else bias_1h
        bias_1d = _timeframe_bias(snapshot.ohlcv_1d) if snapshot.ohlcv_1d else bias_4h

        if bias_4h == bias_1h == bias_15m == "BULLISH":
            mtf_alignment = "ALIGNED_BULL"
        elif bias_4h == bias_1h == bias_15m == "BEARISH":
            mtf_alignment = "ALIGNED_BEAR"
        elif bias_4h == "BEARISH" and bias_1h == "BULLISH":
            mtf_alignment = "COUNTER_TREND"
        else:
            mtf_alignment = "MIXED"

        score = 50.0
        if close > ema20 >= ema50:
            score += 18.0
        elif close < ema20 <= ema50:
            score -= 18.0
        score += 7.0 if close > vwap else -7.0
        if 45.0 <= rsi <= 68.0:
            score += 10.0
        elif rsi > 75.0 or rsi < 25.0:
            score -= 10.0
        if adx >= 25.0:
            score += 5.0
        if mtf_alignment == "ALIGNED_BULL":
            score += 10.0
        elif mtf_alignment == "COUNTER_TREND":
            score -= 20.0
        if snapshot.ohlcv_1d:
            if bias_1d == "BULLISH" and score >= 55.0:
                score += 4.0
            elif bias_1d == "BEARISH" and score <= 45.0:
                score -= 4.0
        if s_plus_long_ready:
            score = max(score, 92.0)
        elif s_plus_short_ready:
            score = min(score, 8.0)
        elif sniper_long_ready:
            score = max(score, 88.0)
        elif sniper_short_ready:
            score = min(score, 12.0)

        score = max(0.0, min(100.0, round(score, 2)))
        bias = "BULLISH" if score >= 60 else ("BEARISH" if score <= 40 else "NEUTRAL")
        sweep_tag = (
            " | S+_ULTRA_LONG"
            if s_plus_long_ready
            else (
                " | S+_ULTRA_SHORT"
                if s_plus_short_ready
                else (
                    " | SNIPER_LONG_SWEEP"
                    if sniper_long_ready
                    else (" | SNIPER_SHORT_SWEEP" if sniper_short_ready else "")
                )
            )
        )
        tf_str = (
            f"1d:{bias_1d}/4h:{bias_4h}/1h:{bias_1h}/15m:{bias_15m}"
            if snapshot.ohlcv_1d
            else f"4h:{bias_4h}/1h:{bias_1h}/15m:{bias_15m}"
        )
        return PluginSignal(
            module_id=self.module_id,
            score=score,
            bias=bias,
            confidence=min(1.0, round(adx / 40.0, 2)),
            summary=(
                f"MTF={mtf_alignment} ({tf_str}), "
                f"RSI={rsi:.1f}, ADX={adx:.1f}, Vol={vol_ratio_20:.2f}x{sweep_tag}"
            ),
            metrics={
                "ema20": round(ema20, 4),
                "ema50": round(ema50, 4),
                "ema80": round(ema80, 4),
                "ema200": round(ema200, 4),
                "ema200_slope_24h": ema200_slope_24h,
                "htf_stack_bull": htf_stack_bull,
                "htf_stack_bear": htf_stack_bear,
                "vol_ratio_20": vol_ratio_20,
                "volume_surge_ok": volume_surge_ok,
                "rsi": round(rsi, 2),
                "atr": round(atr, 4),
                "adx": round(adx, 2),
                "vwap": round(vwap, 4),
                "poc": round(poc_px, 4),
                "dist_ema20_atr": dist_ema20_atr,
                "fomo_chasing": fomo_chasing,
                "macro_ema200_bias": macro_ema200_bias,
                "sniper_long_ready": sniper_long_ready,
                "sniper_short_ready": sniper_short_ready,
                "s_plus_long_ready": s_plus_long_ready,
                "s_plus_short_ready": s_plus_short_ready,
                "trigger_price": trigger_price,
                "trigger_distance_pct": trigger_distance_pct,
                "bias_1d": bias_1d,
                "bias_4h": bias_4h,
                "bias_1h": bias_1h,
                "bias_15m": bias_15m,
                "mtf_alignment": mtf_alignment,
            },
        )
