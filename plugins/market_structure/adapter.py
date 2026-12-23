from __future__ import annotations

from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, PluginSignal


class MarketStructurePlugin(BasePlugin):
    module_id = "market_structure"

    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        bars = snapshot.ohlcv
        if len(bars) < 20:
            return PluginSignal(
                module_id=self.module_id,
                score=50.0,
                bias="NEUTRAL",
                confidence=0.1,
                summary="Insufficient bars for market structure",
            )

        recent = bars[-20:]
        swing_high = max(b.high for b in recent[:-1])
        swing_low = min(b.low for b in recent[:-1])
        price = snapshot.price

        # Nearest logical invalidation stop and room-to-run target
        stop_loss = swing_low * 0.998 if price > swing_low else price * 0.98
        risk = max(price - stop_loss, price * 0.005)
        resistance = max(swing_high, price + risk * 2.2)
        reward = max(resistance - price, 0.0)
        rr_ratio = round(reward / risk, 2) if risk > 0 else 0.0

        bos_bullish = price > swing_high
        score = 55.0 + (20.0 if bos_bullish else 0.0) + (15.0 if rr_ratio >= 2.0 else -15.0)
        score = max(0.0, min(100.0, round(score, 2)))
        veto = "VETO_LOW_RR" if rr_ratio < 2.0 else None

        return PluginSignal(
            module_id=self.module_id,
            score=score,
            bias="BULLISH" if score >= 60 else ("BEARISH" if score <= 40 else "NEUTRAL"),
            confidence=0.75 if rr_ratio >= 2.0 else 0.35,
            summary=f"S={swing_low:.2f}, R={resistance:.2f}, R:R={rr_ratio:.2f}, BOS={bos_bullish}",
            veto_reason=veto,
            metrics={
                "support": round(swing_low, 4),
                "resistance": round(resistance, 4),
                "stop_loss": round(stop_loss, 4),
                "rr_ratio": rr_ratio,
                "bos_bullish": bos_bullish,
            },
        )
