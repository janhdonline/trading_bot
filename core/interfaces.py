from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from core.schemas import MarketSnapshot, PluginSignal


class BasePlugin(ABC):
    module_id: str

    @abstractmethod
    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        """Analyze a MarketSnapshot and return a PluginSignal."""


class BaseExchange(ABC):
    exchange_id: str

    @abstractmethod
    async def fetch_snapshot(self, symbol: str, timeframe: str = "1h") -> MarketSnapshot:
        """Fetch market snapshot in demo/paper mode."""

    @abstractmethod
    async def test_connection(self) -> dict[str, Any]:
        """Verify connectivity without exposing secrets."""


class BaseSocialFeed(ABC):
    feed_id: str

    @abstractmethod
    async def fetch_headlines(self, limit: int = 20) -> list[dict[str, Any]]:
        """Fetch and return raw feed items for firewall sanitization."""


class BaseLLM(ABC):
    @abstractmethod
    async def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        tier: str = "tier2",
        role: str = "judge",
    ) -> dict[str, Any]:
        """Return structured JSON from configured LLM or raise safe-hold error."""
