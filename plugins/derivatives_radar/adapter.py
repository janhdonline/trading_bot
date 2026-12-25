from __future__ import annotations

from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, PluginSignal


class DerivativesRadarPlugin(BasePlugin):
    module_id = "derivatives_radar"

    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        funding = snapshot.funding_rate
        oi_delta = snapshot.oi_delta_pct
        retail_long = snapshot.retail_long_ratio

        crowded_long = funding > 0.0005  # +0.05%
        crowded_short = funding < -0.0005  # -0.05%
        crowded_retail_long = retail_long >= 0.70
        crowded_retail_short = retail_long <= 0.30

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

        if crowded_retail_long:
            score -= 18.0  # contrarian warning: retail overcrowded long
        elif crowded_retail_short:
            score += 15.0  # contrarian fuel: retail overcrowded short

        if oi_delta > 0.015 and not crowded_long:
            score += 10.0
        elif oi_delta < -0.02:
            score -= 8.0

        score = max(0.0, min(100.0, round(score, 2)))
        bias = (
            "BEARISH"
            if (crowded_long or (crowded_retail_long and score <= 48))
            else ("BULLISH" if score >= 65 else "NEUTRAL")
        )
        return PluginSignal(
            module_id=self.module_id,
            score=score,
            bias=bias,
            confidence=0.75,
            summary=(
                f"Funding={funding*100:.4f}%, OI_1h={oi_delta*100:+.2f}%, "
                f"RetailLong={retail_long*100:.1f}%"
            ),
            veto_reason=veto,
            metrics={
                "funding_rate": funding,
                "oi_delta_pct": oi_delta,
                "retail_long_ratio": retail_long,
                "crowded_long": crowded_long,
                "crowded_short": crowded_short,
                "crowded_retail_long": crowded_retail_long,
                "crowded_retail_short": crowded_retail_short,
            },
        )
