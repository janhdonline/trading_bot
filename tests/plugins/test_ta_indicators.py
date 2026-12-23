import pytest

from core.schemas import MarketSnapshot, OHLCVBar
from plugins.ta_indicators.adapter import TAIndicatorsPlugin


def _make_bars(n: int = 60, start_price: float = 100.0) -> list[OHLCVBar]:
    bars = []
    for i in range(n):
        p = start_price + i * 0.5
        bars.append(
            OHLCVBar(
                timestamp=1700000000000 + i * 3600000,
                open=p - 0.3,
                high=p + 1.0,
                low=p - 1.0,
                close=p,
                volume=1000.0 + i * 10,
            )
        )
    return bars


@pytest.mark.asyncio
async def test_ta_indicators_pandas_ta_classic():
    bars = _make_bars(60)
    snap = MarketSnapshot(
        symbol="BTC/USDT",
        price=bars[-1].close,
        bid=bars[-1].close - 0.1,
        ask=bars[-1].close + 0.1,
        spread_pct=0.0002,
        ohlcv=bars,
    )
    plugin = TAIndicatorsPlugin()
    sig = await plugin.analyze(snap)
    assert sig.ok is True
    assert sig.module_id == "ta_indicators"
    assert "ema20" in sig.metrics
    assert "rsi" in sig.metrics
    assert "vwap" in sig.metrics
