import pytest

from core.circuit_breaker import CircuitBreaker
from core.schemas import MarketSnapshot, OHLCVBar
from plugins.derivatives_radar.adapter import DerivativesRadarPlugin
from plugins.macro_regime.adapter import MacroRegimePlugin
from plugins.market_structure.adapter import MarketStructurePlugin
from plugins.ta_indicators.adapter import TAIndicatorsPlugin


def _sample_snapshot(funding: float = 0.0001) -> MarketSnapshot:
    bars = [
        OHLCVBar(
            timestamp=1700000000000 + i * 3600000,
            open=100.0 + i * 0.2,
            high=101.0 + i * 0.2,
            low=99.0 + i * 0.2,
            close=100.5 + i * 0.2,
            volume=500.0,
        )
        for i in range(40)
    ]
    last = bars[-1].close
    return MarketSnapshot(
        symbol="ETH/USDT",
        price=last,
        bid=last - 0.05,
        ask=last + 0.05,
        spread_pct=0.0001,
        funding_rate=funding,
        oi_delta_pct=0.04,
        ohlcv=bars,
    )


@pytest.mark.asyncio
async def test_all_four_starter_plugins_via_circuit_breaker():
    snap = _sample_snapshot(funding=0.0008)  # crowded funding -> veto
    cb = CircuitBreaker(default_timeout_sec=3.0)
    plugins = [
        (TAIndicatorsPlugin(), 3.0),
        (MarketStructurePlugin(), 3.0),
        (DerivativesRadarPlugin(), 3.0),
        (MacroRegimePlugin(), 3.0),
    ]
    signals = await cb.run_all(plugins, snap)
    assert len(signals) == 4
    assert all(s.ok for s in signals)
    deriv = next(s for s in signals if s.module_id == "derivatives_radar")
    assert deriv.veto_reason == "VETO_CROWDED_FUNDING"
