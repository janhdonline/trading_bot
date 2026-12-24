from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from core.interfaces import BasePlugin
from core.schemas import MarketSnapshot, PluginSignal


class MacroRegimePlugin(BasePlugin):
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

        bias = (
            "BULLISH"
            if regime == "TREND_UP"
            else ("BEARISH" if regime == "TREND_DOWN" else "NEUTRAL")
        )
        return PluginSignal(
            module_id=self.module_id,
            score=score,
            bias=bias,
            confidence=0.7,
            summary=f"Regime={regime}",
            metrics={"regime": regime, "macro_event_name": None},
        )
