from __future__ import annotations

import asyncio
import time

from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, PluginSignal


class CircuitBreaker:
    """Runs plugins with strict timeout and exception isolation."""

    def __init__(self, default_timeout_sec: float = 3.0) -> None:
        self.default_timeout_sec = default_timeout_sec

    async def execute_plugin(
        self,
        plugin: BasePlugin,
        snapshot: MarketSnapshot,
        timeout_sec: float | None = None,
    ) -> PluginSignal:
        limit = timeout_sec if timeout_sec is not None else self.default_timeout_sec
        start = time.perf_counter()
        try:
            signal = await asyncio.wait_for(plugin.analyze(snapshot), timeout=limit)
            signal.latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
            signal.ok = True
            return signal
        except asyncio.TimeoutError:
            elapsed = round((time.perf_counter() - start) * 1000.0, 2)
            return PluginSignal(
                module_id=plugin.module_id,
                score=50.0,
                bias="NEUTRAL",
                confidence=0.0,
                summary=f"Plugin timed out after {limit:.1f}s",
                latency_ms=elapsed,
                ok=False,
                error=f"TIMEOUT>{limit}s",
            )
        except Exception as exc:
            elapsed = round((time.perf_counter() - start) * 1000.0, 2)
            return PluginSignal(
                module_id=plugin.module_id,
                score=50.0,
                bias="NEUTRAL",
                confidence=0.0,
                summary=f"Plugin isolated error: {type(exc).__name__}",
                latency_ms=elapsed,
                ok=False,
                error=f"{type(exc).__name__}: {exc}",
            )

    async def run_all(
        self,
        plugins: list[tuple[BasePlugin, float]],
        snapshot: MarketSnapshot,
    ) -> list[PluginSignal]:
        tasks = [
            self.execute_plugin(plugin, snapshot, timeout_sec=timeout)
            for plugin, timeout in plugins
        ]
        if not tasks:
            return []
        return list(await asyncio.gather(*tasks))
