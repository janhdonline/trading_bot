from __future__ import annotations

import pandas as pd
import pandas_ta_classic as ta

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
        bars = snapshot.ohlcv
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
        df["ema200"] = ta.ema(df["close"], length=200) if len(df) >= 200 else df["ema50"]
        df["rsi"] = ta.rsi(df["close"], length=14)
        df["atr"] = ta.atr(df["high"], df["low"], df["close"], length=14)
        adx_df = ta.adx(df["high"], df["low"], df["close"], length=14)

        last = df.iloc[-1]
        close = float(last["close"])
        ema20 = float(last["ema20"]) if pd.notna(last["ema20"]) else close
        ema50 = float(last["ema50"]) if pd.notna(last["ema50"]) else close
        rsi = float(last["rsi"]) if pd.notna(last["rsi"]) else 50.0
        atr = float(last["atr"]) if pd.notna(last["atr"]) else close * 0.01
        adx = (
            float(adx_df["ADX_14"].iloc[-1])
            if adx_df is not None and "ADX_14" in adx_df and pd.notna(adx_df["ADX_14"].iloc[-1])
            else 20.0
        )

        tp = (df["high"] + df["low"] + df["close"]) / 3.0
        vol_sum = float(df["volume"].sum()) or 1.0
        vwap = float((tp * df["volume"]).sum() / vol_sum)

        bias_1h = "BULLISH" if close > ema20 >= ema50 else (
            "BEARISH" if close < ema20 <= ema50 else "NEUTRAL"
        )
        bias_4h = _timeframe_bias(snapshot.ohlcv_4h) if snapshot.ohlcv_4h else bias_1h
        bias_15m = _timeframe_bias(snapshot.ohlcv_15m) if snapshot.ohlcv_15m else bias_1h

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

        score = max(0.0, min(100.0, round(score, 2)))
        bias = "BULLISH" if score >= 60 else ("BEARISH" if score <= 40 else "NEUTRAL")
        return PluginSignal(
            module_id=self.module_id,
            score=score,
            bias=bias,
            confidence=min(1.0, round(adx / 40.0, 2)),
            summary=(
                f"MTF={mtf_alignment} (4h:{bias_4h}/1h:{bias_1h}/15m:{bias_15m}), "
                f"RSI={rsi:.1f}, ADX={adx:.1f}"
            ),
            metrics={
                "ema20": round(ema20, 4),
                "ema50": round(ema50, 4),
                "rsi": round(rsi, 2),
                "atr": round(atr, 4),
                "adx": round(adx, 2),
                "vwap": round(vwap, 4),
                "bias_4h": bias_4h,
                "bias_1h": bias_1h,
                "bias_15m": bias_15m,
                "mtf_alignment": mtf_alignment,
            },
        )
