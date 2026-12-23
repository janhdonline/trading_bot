from __future__ import annotations

from connectors.social.firewall import wrap_untrusted_feed
from core.circuit_breaker import CircuitBreaker
from core.interfaces import BasePlugin
from core.schemas import FactSheet, MarketSnapshot
from intelligence.knowledge_base import KnowledgeBase


class FactBuilder:
    """Runs enabled plugins concurrently via CircuitBreaker into one compact FactSheet."""

    def __init__(
        self,
        circuit_breaker: CircuitBreaker | None = None,
        knowledge_base: KnowledgeBase | None = None,
    ) -> None:
        self.circuit_breaker = circuit_breaker or CircuitBreaker(default_timeout_sec=3.0)
        self.knowledge_base = knowledge_base

    async def build(
        self,
        snapshot: MarketSnapshot,
        plugins: list[tuple[BasePlugin, float]],
        raw_headlines: list[str] | None = None,
    ) -> FactSheet:
        signals = await self.circuit_breaker.run_all(plugins, snapshot)

        regime = "RANGE"
        macro_active = False
        macro_name: str | None = None
        rr_ratio = 0.0
        supports: list[float] = []
        resistances: list[float] = []

        for sig in signals:
            if sig.module_id == "macro_regime" and sig.ok:
                regime = str(sig.metrics.get("regime", "RANGE"))
                macro_name = sig.metrics.get("macro_event_name")
                macro_active = regime == "MACRO_EVENT"
            elif sig.module_id == "market_structure" and sig.ok:
                rr_ratio = float(sig.metrics.get("rr_ratio", 0.0))
                if "support" in sig.metrics:
                    supports.append(float(sig.metrics["support"]))
                if "resistance" in sig.metrics:
                    resistances.append(float(sig.metrics["resistance"]))

        sanitized_news = wrap_untrusted_feed(raw_headlines or [], max_items=10)

        hit_rate: float | None = None
        case_count = 0
        if self.knowledge_base is not None:
            hit_rate, case_count = self.knowledge_base.get_similar_case_stats(
                snapshot.symbol, regime
            )

        return FactSheet(
            symbol=snapshot.symbol,
            regime=regime,
            price=snapshot.price,
            spread_pct=snapshot.spread_pct,
            funding_rate=snapshot.funding_rate,
            oi_delta_pct=snapshot.oi_delta_pct,
            rr_ratio=rr_ratio,
            support_levels=supports,
            resistance_levels=resistances,
            plugin_signals=signals,
            sanitized_news=sanitized_news,
            similar_case_hit_rate=hit_rate,
            similar_case_count=case_count,
            macro_event_active=macro_active,
            macro_event_name=macro_name,
        )
