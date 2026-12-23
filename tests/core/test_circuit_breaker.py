import asyncio

import pytest

from core.circuit_breaker import CircuitBreaker
from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, PluginSignal


class SlowPlugin(BasePlugin):
    module_id = "slow_test"

    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        await asyncio.sleep(0.5)
        return PluginSignal(module_id=self.module_id, score=90.0)


class CrashingPlugin(BasePlugin):
    module_id = "crash_test"

    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        raise RuntimeError("boom")


@pytest.mark.asyncio
async def test_circuit_breaker_isolates_timeout_and_crash():
    snap = MarketSnapshot(
        symbol="BTC/USDT", price=95000.0, bid=94995.0, ask=95005.0, spread_pct=0.0001
    )
    cb = CircuitBreaker(default_timeout_sec=0.05)
    signals = await cb.run_all([(SlowPlugin(), 0.05), (CrashingPlugin(), 0.5)], snap)
    assert len(signals) == 2
    assert signals[0].ok is False
    assert "TIMEOUT" in (signals[0].error or "")
    assert signals[1].ok is False
    assert "RuntimeError" in (signals[1].error or "")
