from __future__ import annotations

from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, PluginSignal


class DerivativesRadarPlugin(BasePlugin):
    module_id = "derivatives_radar"

    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        funding = snapshot.funding_rate
        oi_delta = snapshot.oi_delta_pct

        crowded_long = funding > 0.0005  # +0.05%
        crowded_short = funding < -0.0005  # -0.05%
        veto: str | None = None
        if crowded_long:
            veto = "VETO_CROWDED_FUNDING"
        elif crowded_short:
            veto = "VETO_CROWDED_SHORT_FUNDING"

        score = 65.0
        if crowded_long:
            score -= 35.0
        elif crowded_short:
            score += 15.0  # short-squeeze fuel (bullish skew, risky for shorts)
        elif funding < 0.0:
            score += 10.0
        if oi_delta > 0.03 and not crowded_long:
            score += 10.0

        score = max(0.0, min(100.0, round(score, 2)))
        bias = "BEARISH" if crowded_long else ("BULLISH" if score >= 65 else "NEUTRAL")
        return PluginSignal(
            module_id=self.module_id,
            score=score,
            bias=bias,
            confidence=0.7,
            summary=f"Funding={funding*100:.4f}%, OI_delta={oi_delta*100:.2f}%",
            veto_reason=veto,
            metrics={
                "funding_rate": funding,
                "oi_delta_pct": oi_delta,
                "crowded_long": crowded_long,
                "crowded_short": crowded_short,
            },
        )
