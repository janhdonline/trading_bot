import pytest

from core.schemas import MarketSnapshot, OHLCVBar
from plugins.ml_regime_calibrator.adapter import MLRegimeCalibratorPlugin
from plugins.orderflow_radar.adapter import OrderflowRadarPlugin
from plugins.ta_indicators.adapter import TAIndicatorsPlugin


def _bars(n: int = 60, slope: float = 0.5, chop: bool = False) -> list[OHLCVBar]:
    bars: list[OHLCVBar] = []
    p = 100.0
    for i in range(n):
        delta = (1.5 if i % 2 == 0 else -1.5) if chop else slope
        p = max(10.0, p + delta)
        bars.append(
            OHLCVBar(
                timestamp=1700000000000 + i * 3600000,
                open=p - 0.2,
                high=p + 0.8,
                low=p - 0.8,
                close=p,
                volume=500.0 + i * 5,
            )
        )
    return bars


@pytest.mark.asyncio
async def test_orderflow_radar_scores_bid_absorption_and_vetoes_wide_spread():
    snap_bull = MarketSnapshot(
        symbol="BTC/USDT",
        price=95000.0,
        bid=94995.0,
        ask=95005.0,
        spread_pct=0.0001,
        orderbook_imbalance=0.28,
        cvd_delta=125.0,
    )
    plugin = OrderflowRadarPlugin()
    sig = await plugin.analyze(snap_bull)
    assert sig.ok is True
    assert sig.bias == "BULLISH"
    assert sig.score >= 85.0

    snap_wide = snap_bull.model_copy(update={"spread_pct": 0.0025})
    sig_wide = await plugin.analyze(snap_wide)
    assert sig_wide.veto_reason == "VETO_HIGH_SPREAD"


@pytest.mark.asyncio
async def test_ml_regime_calibrator_distinguishes_clean_trend_vs_chop():
    plugin = MLRegimeCalibratorPlugin()
    trend_bars = _bars(40, slope=0.6)
    chop_bars = _bars(40, chop=True)

    snap_trend = MarketSnapshot(
        symbol="ETH/USDT",
        price=trend_bars[-1].close,
        bid=trend_bars[-1].close - 0.05,
        ask=trend_bars[-1].close + 0.05,
        spread_pct=0.0001,
        ohlcv=trend_bars,
    )
    snap_chop = snap_trend.model_copy(update={"price": chop_bars[-1].close, "ohlcv": chop_bars})

    s_trend = await plugin.analyze(snap_trend)
    s_chop = await plugin.analyze(snap_chop)
    assert s_trend.metrics["regime_quality"] == "CLEAN_TREND"
    assert s_chop.metrics["regime_quality"] == "CHOP_NOISE"
    assert s_trend.score > s_chop.score


@pytest.mark.asyncio
async def test_ta_indicators_mtf_alignment_detects_counter_trend():
    plugin = TAIndicatorsPlugin()
    bull_bars = _bars(60, slope=0.5)
    bear_4h = _bars(60, slope=-0.5)
    snap = MarketSnapshot(
        symbol="SOL/USDT",
        price=bull_bars[-1].close,
        bid=bull_bars[-1].close - 0.05,
        ask=bull_bars[-1].close + 0.05,
        spread_pct=0.0001,
        ohlcv=bull_bars,
        ohlcv_4h=bear_4h,
        ohlcv_15m=bull_bars,
    )
    sig = await plugin.analyze(snap)
    assert sig.metrics["mtf_alignment"] == "COUNTER_TREND"
