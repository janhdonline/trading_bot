from __future__ import annotations

from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, PluginSignal


class OrderflowRadarPlugin(BasePlugin):
    """Microstructure plugin scoring L2 orderbook depth imbalance and CVD absorption."""

    module_id = "orderflow_radar"

    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        imbalance = snapshot.orderbook_imbalance  # [-1.0, +1.0]
        cvd = snapshot.cvd_delta

        score = 50.0
        # Strong bid depth absorption (+10% or more bid skew)
        if imbalance >= 0.15:
            score += 22.0
        elif imbalance >= 0.05:
            score += 10.0
        elif imbalance <= -0.20:
            score -= 25.0
        elif imbalance <= -0.08:
            score -= 12.0

        # Taker buy aggression (CVD > 0) confirms absorption
        if cvd > 0:
            score += 18.0
        elif cvd < 0:
            score -= 15.0

        # Penalty if spread is abnormally wide
        veto: str | None = None
        if snapshot.spread_pct > 0.0012:
            score -= 20.0
            veto = "VETO_HIGH_SPREAD"

        score = max(0.0, min(100.0, round(score, 2)))
        bias = "BULLISH" if score >= 62 else ("BEARISH" if score <= 38 else "NEUTRAL")
        conf = min(1.0, round(abs(imbalance) * 2.5 + (0.25 if cvd != 0 else 0.0), 2))
        return PluginSignal(
            module_id=self.module_id,
            score=score,
            bias=bias,
            confidence=conf,
            summary=f"L2 Imbalance={imbalance:+.2%}, CVD={cvd:+.2f}",
            veto_reason=veto,
            metrics={
                "orderbook_imbalance": imbalance,
                "cvd_delta": cvd,
                "bid_depth_usd": snapshot.bid_depth_usd,
                "ask_depth_usd": snapshot.ask_depth_usd,
            },
        )
