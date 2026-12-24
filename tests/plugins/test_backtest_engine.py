import pytest

from core.schemas import OHLCVBar
from plugins.backtest_engine.adapter import run_backtest


@pytest.mark.asyncio
async def test_backtest_engine_replays_bars_with_risk_engine():
    bars = []
    p = 100.0
    for i in range(90):
        # Realistic trend: 4 bars up, 2 bars pullback -> RSI ~55-64, ADX > 22, ER > 0.30
        step = 0.65 if (i % 6 < 4) else -0.60
        p += step
        bars.append(
            OHLCVBar(
                timestamp=1700000000000 + i * 3600000,
                open=p - 0.25,
                high=p + 0.75,
                low=p - 0.75,
                close=p,
                volume=500.0 + i * 5,
            )
        )
    res = await run_backtest("BTC/USDT", bars, equity_usd=10000.0)
    assert res["symbol"] == "BTC/USDT"
    assert res["trades_simulated"] >= 1
    assert "fee_model" in res
    assert "oos_metrics" in res
    assert "profit_factor" in res
    assert "oos_expectancy_pct" in res
    assert res["metrics"]["win_rate_pct"] >= 0.0
