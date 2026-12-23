from __future__ import annotations

from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, PluginSignal


class TemplatePlugin(BasePlugin):
    module_id = "_template_plugin"

    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        return PluginSignal(
            module_id=self.module_id,
            score=50.0,
            bias="NEUTRAL",
            confidence=0.1,
            summary=f"Template checked {snapshot.symbol} at {snapshot.price}",
        )
