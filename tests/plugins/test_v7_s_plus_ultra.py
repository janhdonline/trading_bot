from __future__ import annotations

import pytest

from core.schemas import MarketSnapshot, OHLCVBar
from plugins.backtest_engine.adapter import run_backtest
from plugins.ta_indicators.adapter import TAIndicatorsPlugin


def _make_s_plus_long_bars(n: int = 260) -> list[OHLCVBar]:
    """Build uptrend with EMA80 > EMA200, positive slope, panic RSI dip, and high-vol engulfing."""
    bars: list[OHLCVBar] = []
    px = 100.0
    ts = 1_700_000_000_000
    for i in range(n - 6):
        o = px
        c = px * 1.0022
        bars.append(
            OHLCVBar(
                timestamp=ts + i * 3_600_000,
                open=o,
                high=max(o, c) * 1.0018,
                low=min(o, c) * 0.9985,
                close=c,
                volume=100.0,
            )
        )
        px = c

    for j in range(5):
        idx = n - 6 + j
        o = px
        c = px * 0.9905
        bars.append(
            OHLCVBar(
                timestamp=ts + idx * 3_600_000,
                open=o,
                high=o * 1.001,
                low=c * 0.998,
                close=c,
                volume=120.0,
            )
        )
        px = c

    prev = bars[-1]
    bars.append(
        OHLCVBar(
            timestamp=ts + (n - 1) * 3_600_000,
            open=prev.close * 0.999,
            high=prev.open * 1.009,
            low=prev.low * 0.998,
            close=prev.open * 1.005,
            volume=240.0,  # >= 1.10x MA20 reversal volume surge
        )
    )
    return bars


@pytest.mark.asyncio
async def test_ta_indicators_detects_s_plus_ultra_long_and_trigger_distance() -> None:
    bars = _make_s_plus_long_bars()
    snap = MarketSnapshot(
        symbol="ETH/USDT",
        timeframe="1h",
        ohlcv=bars,
        ohlcv_4h=bars[-120:],
        ohlcv_15m=bars[-120:],
        price=bars[-1].close,
        bid=bars[-1].close * 0.9999,
        ask=bars[-1].close * 1.0001,
        spread_pct=0.0002,
    )
    sig = await TAIndicatorsPlugin().analyze(snap)
    assert sig.ok is True
    assert sig.metrics["htf_stack_bull"] is True
    assert sig.metrics["ema200_slope_24h"] > 0.0
    assert sig.metrics["volume_surge_ok"] is True
    assert sig.metrics["s_plus_long_ready"] is True
    assert "trigger_distance_pct" in sig.metrics
    assert "S+_ULTRA_LONG" in sig.summary


@pytest.mark.asyncio
async def test_backtest_engine_supports_s_plus_ultra_strategy() -> None:
    bars: list[OHLCVBar] = []
    px = 100.0
    ts = 1_700_000_000_000
    for i in range(420):
        step = i % 35
        if 25 <= step <= 29:
            c = px * 0.990
            vol = 110.0
        elif step == 30:
            c = px * 1.024
            vol = 260.0
        else:
            c = px * 1.0020
            vol = 100.0
        bars.append(
            OHLCVBar(
                timestamp=ts + i * 3_600_000,
                open=px,
                high=max(px, c) * 1.003,
                low=min(px, c) * 0.997,
                close=c,
                volume=vol,
            )
        )
        px = c

    res = await run_backtest(
        "ETH/USDT",
        bars,
        equity_usd=10000.0,
        bidirectional=True,
        strategy="s_plus_ultra",
        btc_bars=bars,
    )
    assert res["strategy"] == "s_plus_ultra"
    assert res["bars_tested"] == 420
    assert res["trades_simulated"] >= 1
    assert "monte_carlo_p95_dd_pct" in res
