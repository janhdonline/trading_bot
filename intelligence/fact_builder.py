from __future__ import annotations

from typing import Any

from connectors.social.firewall import wrap_untrusted_feed
from core.circuit_breaker import CircuitBreaker
from core.indicators import compute_volume_profile, detect_fvg_zones
from core.interfaces import BasePlugin
from core.schemas import FactSheet, MarketSnapshot
from intelligence.confluence_gate import ConfluenceGate
from intelligence.knowledge_base import KnowledgeBase


class FactBuilder:
    """Runs enabled plugins concurrently via CircuitBreaker and scores ConfluenceGate."""

    def __init__(
        self,
        circuit_breaker: CircuitBreaker | None = None,
        knowledge_base: KnowledgeBase | None = None,
        confluence_gate: ConfluenceGate | None = None,
    ) -> None:
        self.circuit_breaker = circuit_breaker or CircuitBreaker(default_timeout_sec=3.0)
        self.knowledge_base = knowledge_base
        self.confluence_gate = confluence_gate or ConfluenceGate()

    async def build(
        self,
        snapshot: MarketSnapshot,
        plugins: list[tuple[BasePlugin, float]],
        raw_headlines: list[str] | None = None,
        btc_correlation: float | None = None,
    ) -> FactSheet:
        signals = await self.circuit_breaker.run_all(plugins, snapshot)

        regime = "RANGE"
        macro_active = False
        macro_name: str | None = None
        rr_ratio = 0.0
        atr_14 = 0.0
        supports: list[float] = []
        resistances: list[float] = []
        volume_profile: dict[str, float] = {}
        fvg_zones: list[dict[str, Any]] = []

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
                if sig.metrics.get("poc"):
                    volume_profile = {
                        "poc": float(sig.metrics["poc"]),
                        "vah": float(sig.metrics.get("vah", sig.metrics["poc"])),
                        "val": float(sig.metrics.get("val", sig.metrics["poc"])),
                    }
                if isinstance(sig.metrics.get("fvg_zones"), list):
                    fvg_zones = list(sig.metrics["fvg_zones"])
            elif sig.module_id == "ta_indicators" and sig.ok:
                atr_14 = float(sig.metrics.get("atr", 0.0))

        if not volume_profile and snapshot.ohlcv:
            volume_profile = compute_volume_profile(snapshot.ohlcv)
        if not fvg_zones and snapshot.ohlcv:
            fvg_zones = detect_fvg_zones(snapshot.ohlcv)

        sanitized_news = wrap_untrusted_feed(raw_headlines or [], max_items=10)

        hit_rate: float | None = None
        case_count = 0
        brier_score: float | None = None
        if self.knowledge_base is not None:
            hit_rate, case_count = self.knowledge_base.get_similar_case_stats(
                snapshot.symbol, regime
            )
            cal = self.knowledge_base.get_calibration_stats()
            brier_score = cal.get("brier_score")

        confluence = self.confluence_gate.evaluate(
            signals,
            similar_case_hit_rate=hit_rate,
            similar_case_count=case_count,
            symbol=snapshot.symbol,
            btc_macro_bias=snapshot.btc_macro_bias,
            exchange_basis_pct=snapshot.exchange_basis_pct,
        )

        return FactSheet(
            symbol=snapshot.symbol,
            regime=regime,
            price=snapshot.price,
            spread_pct=snapshot.spread_pct,
            funding_rate=snapshot.funding_rate,
            oi_delta_pct=snapshot.oi_delta_pct,
            retail_long_ratio=snapshot.retail_long_ratio,
            bybit_mark_price=snapshot.bybit_mark_price,
            exchange_basis_pct=snapshot.exchange_basis_pct,
            btc_macro_bias=snapshot.btc_macro_bias,
            orderbook_imbalance=snapshot.orderbook_imbalance,
            cvd_delta=snapshot.cvd_delta,
            rr_ratio=rr_ratio,
            support_levels=supports,
            resistance_levels=resistances,
            plugin_signals=signals,
            sanitized_news=sanitized_news,
            similar_case_hit_rate=hit_rate,
            similar_case_count=case_count,
            macro_event_active=macro_active,
            macro_event_name=macro_name,
            mtf_alignment=confluence.mtf_alignment,
            confluence_score=confluence.score,
            aligned_plugins=confluence.aligned_plugins,
            total_plugins=confluence.total_plugins,
            confluence_passed=confluence.passed,
            confluence_reasons=confluence.reasons,
            recommended_side=confluence.side,
            setup_grade=confluence.setup_grade,
            trigger_price=confluence.trigger_price,
            trigger_distance_pct=confluence.trigger_distance_pct,
            trigger_plan=confluence.trigger_plan,
            pair_edge_tier=confluence.pair_edge_tier,
            checklist_6pt=confluence.checklist_6pt,
            checklist_8pt=confluence.checklist_8pt,
            atr_14=atr_14,
            brier_score=brier_score,
            volume_profile=volume_profile,
            fvg_zones=fvg_zones,
            btc_correlation=btc_correlation,
            macro_context=snapshot.macro_context,
        )
