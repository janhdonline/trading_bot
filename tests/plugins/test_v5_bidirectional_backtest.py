import pytest

from core.schemas import OHLCVBar
from plugins.backtest_engine.adapter import run_backtest


def _make_trend_bars(direction: int, count: int = 260) -> list[OHLCVBar]:
    """Generate realistic oscillating bull (+1) or bear (-1) candles inside trend RSI bands."""
    bars: list[OHLCVBar] = []
    price = 2000.0
    pattern = [9.0, 8.0, 7.0, -6.0, -5.0, 6.0, -4.0]
    for i in range(count):
        step = pattern[i % len(pattern)] * direction
        o = price
        c = max(100.0, price + step)
        h = max(o, c) + 4.0
        lo = max(20.0, min(o, c) - 4.0)
        bars.append(
            OHLCVBar(
                timestamp=1_700_000_000_000 + i * 3_600_000,
                open=round(o, 2),
                high=round(h, 2),
                low=round(lo, 2),
                close=round(c, 2),
                volume=500.0,
            )
        )
        price = c
    return bars


@pytest.mark.asyncio
async def test_bidirectional_backtest_executes_shorts_in_bear_trend():
    bear_bars = _make_trend_bars(direction=-1, count=260)
    bi = await run_backtest("BTC/USDT", bear_bars, bidirectional=True)
    lo = await run_backtest("BTC/USDT", bear_bars, bidirectional=False)

    assert bi["mode"] == "BIDIRECTIONAL"
    assert bi["short_stats"]["trades"] > 0
    assert bi["long_stats"]["trades"] == 0
    assert lo["short_stats"]["trades"] == 0
    assert any(t["side"] == "SHORT" for t in bi["trades"])


@pytest.mark.asyncio
async def test_bidirectional_backtest_executes_longs_in_bull_trend():
    bull_bars = _make_trend_bars(direction=1, count=260)
    bi = await run_backtest("ETH/USDT", bull_bars, bidirectional=True)

    assert bi["long_stats"]["trades"] > 0
    assert bi["short_stats"]["trades"] == 0
    assert any(t["side"] == "LONG" for t in bi["trades"])
