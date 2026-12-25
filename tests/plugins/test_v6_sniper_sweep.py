from __future__ import annotations

import pytest

from core.schemas import MarketSnapshot, OHLCVBar
from plugins.backtest_engine.adapter import run_backtest
from plugins.ta_indicators.adapter import TAIndicatorsPlugin


def _make_sniper_long_candles(n: int = 260) -> list[OHLCVBar]:
    """Build deterministic uptrend above EMA200 with a sharp RSI panic dip and bullish engulfing."""
    bars: list[OHLCVBar] = []
    px = 100.0
    ts = 1_700_000_000_000
    for i in range(n - 6):
        o = px
        c = px * 1.0018
        h = max(o, c) * 1.0015
        low = min(o, c) * 0.9985
        bars.append(
            OHLCVBar(timestamp=ts + i * 3_600_000, open=o, high=h, low=low, close=c, volume=100)
        )
        px = c

    # 5 panic red candles pulling RSI sharply down while staying above EMA200
    for j in range(5):
        idx = n - 6 + j
        o = px
        c = px * 0.991
        bars.append(
            OHLCVBar(
                timestamp=ts + idx * 3_600_000,
                open=o,
                high=o * 1.001,
                low=c * 0.998,
                close=c,
                volume=180,
            )
        )
        px = c

    # Final bullish reversal engulfing candle closing above previous open
    prev = bars[-1]
    bars.append(
        OHLCVBar(
            timestamp=ts + (n - 1) * 3_600_000,
            open=prev.close * 0.999,
            high=prev.open * 1.008,
            low=prev.low * 0.998,
            close=prev.open * 1.004,
            volume=260,
        )
    )
    return bars


@pytest.mark.asyncio
async def test_ta_indicators_detects_sniper_sweep_long() -> None:
    candles = _make_sniper_long_candles()
    snap = MarketSnapshot(
        symbol="BTC/USDT",
        timeframe="1h",
        ohlcv=candles,
        ohlcv_4h=candles[-120:],
        ohlcv_15m=candles[-120:],
        price=candles[-1].close,
        bid=candles[-1].close * 0.9999,
        ask=candles[-1].close * 1.0001,
        spread_pct=0.0002,
    )
    sig = await TAIndicatorsPlugin().analyze(snap)
    assert sig.ok is True
    assert sig.metrics["macro_ema200_bias"] == "BULLISH"
    assert sig.metrics["sniper_long_ready"] is True
    assert sig.metrics["fomo_chasing"] is False
    assert sig.metrics["trigger_price"] > 0


@pytest.mark.asyncio
async def test_ta_indicators_flags_fomo_chasing() -> None:
    candles = _make_sniper_long_candles()
    last = candles[-1]
    candles.append(
        OHLCVBar(
            timestamp=last.timestamp + 3_600_000,
            open=last.close,
            high=last.close * 1.09,
            low=last.close,
            close=last.close * 1.085,
            volume=500,
        )
    )
    snap = MarketSnapshot(
        symbol="ETH/USDT",
        timeframe="1h",
        ohlcv=candles,
        price=candles[-1].close,
        bid=candles[-1].close * 0.9999,
        ask=candles[-1].close * 1.0001,
        spread_pct=0.0002,
    )
    sig = await TAIndicatorsPlugin().analyze(snap)
    assert sig.ok is True
    assert sig.metrics["fomo_chasing"] is True


@pytest.mark.asyncio
async def test_backtest_engine_supports_sniper_sweep_strategy() -> None:
    bars: list[OHLCVBar] = []
    px = 100.0
    ts = 1_700_000_000_000
    for i in range(420):
        step = i % 35
        if 25 <= step <= 29:
            c = px * 0.990
        elif step == 30:
            c = px * 1.022
        else:
            c = px * 1.0018
        bars.append(
            OHLCVBar(
                timestamp=ts + i * 3_600_000,
                open=px,
                high=max(px, c) * 1.003,
                low=min(px, c) * 0.997,
                close=c,
                volume=150.0,
            )
        )
        px = c

    res = await run_backtest(
        "BTC/USDT", bars, equity_usd=10000.0, bidirectional=True, strategy="sniper_sweep"
    )
    assert res["strategy"] == "sniper_sweep"
    assert res["bars_tested"] == 420
    assert res["trades_simulated"] >= 1
    assert "monte_carlo_p95_dd_pct" in res
