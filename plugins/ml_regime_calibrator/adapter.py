from __future__ import annotations

import math

from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, PluginSignal


class MLRegimeCalibratorPlugin(BasePlugin):
    """Statistical volatility/efficiency-ratio regime scorer (Kaufman ER + z-score)."""

    module_id = "ml_regime_calibrator"

    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        bars = snapshot.ohlcv
        if len(bars) < 20:
            return PluginSignal(
                module_id=self.module_id,
                score=50.0,
                bias="NEUTRAL",
                confidence=0.2,
                summary="Insufficient history for regime calibration",
            )

        closes = [b.close for b in bars[-20:]]
        net_change = closes[-1] - closes[0]
        path_len = sum(abs(closes[i] - closes[i - 1]) for i in range(1, len(closes)))
        efficiency_ratio = abs(net_change) / path_len if path_len > 0 else 0.0

        mean = sum(closes) / len(closes)
        var = sum((c - mean) ** 2 for c in closes) / len(closes)
        std = math.sqrt(var) if var > 0 else 1e-6
        z_score = (closes[-1] - mean) / std

        # Clean trending regime: high efficiency ratio (>= 0.35) and not overextended (z <= 2.2)
        score = 50.0
        if efficiency_ratio >= 0.35 and net_change > 0:
            score += 28.0
        elif efficiency_ratio >= 0.35 and net_change < 0:
            score -= 28.0
        elif efficiency_ratio < 0.15:
            # High chop / noise -> penalize directional bets
            score -= 15.0

        if 0.0 <= z_score <= 1.8:
            score += 12.0
        elif z_score > 2.5:
            score -= 15.0  # Mean-reversion risk

        score = max(0.0, min(100.0, round(score, 2)))
        bias = "BULLISH" if score >= 62 else ("BEARISH" if score <= 38 else "NEUTRAL")
        regime_quality = (
            "CLEAN_TREND"
            if efficiency_ratio >= 0.35
            else ("CHOP_NOISE" if efficiency_ratio < 0.15 else "TRANSITION")
        )
        return PluginSignal(
            module_id=self.module_id,
            score=score,
            bias=bias,
            confidence=min(1.0, round(efficiency_ratio * 1.4, 2)),
            summary=f"RegimeQuality={regime_quality}, ER={efficiency_ratio:.2f}, Z={z_score:+.2f}",
            metrics={
                "efficiency_ratio": round(efficiency_ratio, 4),
                "z_score": round(z_score, 3),
                "regime_quality": regime_quality,
            },
        )
