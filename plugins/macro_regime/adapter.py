from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, PluginSignal


class MacroRegimePlugin(BasePlugin):
    """Pure deterministic macro & intermarket regime scorer (no_network_calls)."""

    module_id = "macro_regime"

    def __init__(self, events_path: str | Path = "config/events_calendar.json") -> None:
        self.events_path = Path(events_path)

    def _check_macro_event(self, now_utc: datetime) -> tuple[bool, str | None]:
        if not self.events_path.exists():
            return False, None
        data = json.loads(self.events_path.read_text(encoding="utf-8"))
        for ev in data.get("events", []):
            if ev.get("impact") != "HIGH":
                continue
            ev_dt = datetime.fromisoformat(ev["timestamp_utc"].replace("Z", "+00:00"))
            if abs((now_utc - ev_dt).total_seconds()) <= 7200:
                return True, ev.get("name", "HIGH_IMPACT_EVENT")
        return False, None

    async def analyze(self, snapshot: MarketSnapshot) -> PluginSignal:
        now = snapshot.timestamp_utc or datetime.now(timezone.utc)
        ctx: dict[str, Any] = snapshot.macro_context or {}

        if ctx.get("black_swan_active"):
            reason = str(ctx.get("black_swan_reason") or "Systemic Black Swan")
            return PluginSignal(
                module_id=self.module_id,
                score=10.0,
                bias="BEARISH",
                confidence=0.98,
                summary=f"BLACK_SWAN active ({reason[:80]})",
                veto_reason="BLACK_SWAN_CATALYST",
                metrics={"regime": "BLACK_SWAN", "macro_event_name": reason[:80]},
            )

        if ctx.get("in_blackout"):
            ev_name = str(ctx.get("active_event") or "USD High-Impact News")
            return PluginSignal(
                module_id=self.module_id,
                score=20.0,
                bias="NEUTRAL",
                confidence=0.95,
                summary=f"MACRO_BLACKOUT active ({ev_name} -30m/+15m)",
                veto_reason="VETO_MACRO_EVENT_WINDOW",
                metrics={"regime": "MACRO_EVENT", "macro_event_name": ev_name},
            )

        macro_active, macro_name = self._check_macro_event(now)
        if macro_active:
            return PluginSignal(
                module_id=self.module_id,
                score=20.0,
                bias="NEUTRAL",
                confidence=0.95,
                summary=f"MACRO_EVENT active ({macro_name} within +-2h)",
                veto_reason="VETO_MACRO_WINDOW",
                metrics={"regime": "MACRO_EVENT", "macro_event_name": macro_name},
            )

        bars = snapshot.ohlcv
        if len(bars) < 10:
            regime = "RANGE"
            score = 50.0
        else:
            closes = [b.close for b in bars[-10:]]
            pct_move = (closes[-1] - closes[0]) / closes[0] if closes[0] > 0 else 0.0
            volatility = (max(closes) - min(closes)) / closes[0] if closes[0] > 0 else 0.0
            if volatility > 0.08:
                regime = "CHOP_HIGH_VOL"
                score = 40.0
            elif pct_move > 0.02:
                regime = "TREND_UP"
                score = 75.0
            elif pct_move < -0.02:
                regime = "TREND_DOWN"
                score = 22.0
            else:
                regime = "RANGE"
                score = 55.0

        stance = str(ctx.get("macro_stance") or "NEUTRAL").upper()
        liq = str(ctx.get("liquidity_regime") or "FLAT").upper()
        if stance == "RISK_ON":
            score += 6.0
        elif stance == "RISK_OFF":
            score -= 8.0
        if liq == "EXPANDING":
            score += 4.0
        elif liq == "CONTRACTING":
            score -= 4.0
        score = max(0.0, min(100.0, round(score, 2)))

        if regime == "TREND_UP" or (stance == "RISK_ON" and score >= 65.0):
            bias = "BULLISH"
        elif regime == "TREND_DOWN" or (stance == "RISK_OFF" and score <= 45.0):
            bias = "BEARISH"
        else:
            bias = "NEUTRAL"

        summary_parts = [f"Regime={regime}"]
        if ctx:
            summary_parts.append(f"Macro={stance}")
            summary_parts.append(f"Stables={liq}")
        return PluginSignal(
            module_id=self.module_id,
            score=score,
            bias=bias,
            confidence=0.75 if ctx else 0.7,
            summary=", ".join(summary_parts),
            metrics={
                "regime": regime,
                "macro_event_name": None,
                "macro_stance": stance,
                "liquidity_regime": liq,
            },
        )
