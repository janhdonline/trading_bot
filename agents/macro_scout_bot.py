from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from typing import Any, Literal

from connectors.macro.econ_calendar import EconomicCalendarFeed
from connectors.macro.fundamental_sentiment_feed import FundamentalSentimentFeed
from connectors.macro.intermarket_feed import IntermarketFeed
from core.schemas import AgentHeartbeat


class MacroScoutBot:
    """Bot 1: Aggregates Yahoo Intermarket, Forex Factory/Firestore Calendar & DeFiLlama/F&G."""

    def __init__(
        self,
        intermarket: IntermarketFeed | None = None,
        calendar: EconomicCalendarFeed | None = None,
        fundamentals: FundamentalSentimentFeed | None = None,
    ) -> None:
        self.intermarket = intermarket or IntermarketFeed()
        self.calendar = calendar or EconomicCalendarFeed()
        self.fundamentals = fundamentals or FundamentalSentimentFeed()

    async def run(
        self,
        headlines: list[str] | None = None,
        now_utc: datetime | None = None,
    ) -> tuple[dict[str, Any], AgentHeartbeat]:
        t0 = time.perf_counter()
        now = now_utc or datetime.now(timezone.utc)

        im_res, cal_res, fund_res = await asyncio.gather(
            self.intermarket.fetch(now_utc=now),
            self.calendar.check_blackout_window(now_utc=now),
            self.fundamentals.fetch(headlines=headlines, now_utc=now),
        )
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        in_blackout = bool(cal_res.get("in_blackout"))
        active_ev = cal_res.get("active_event")
        swan_active = bool(fund_res.get("black_swan_active"))
        swan_reason = fund_res.get("black_swan_reason")
        stance = str(im_res.get("macro_stance") or "NEUTRAL")
        liq = str(fund_res.get("liquidity_regime") or "FLAT")
        fng_val = int(fund_res.get("fear_greed_value") or 50)
        fng_lbl = str(fund_res.get("fear_greed_label") or "Neutral")

        status: Literal["OK", "WARN", "VETO", "ERROR", "IDLE"] = "OK"
        if swan_active:
            status = "VETO"
            headline = f"BLACK SWAN: {str(swan_reason or 'Systemic risk')[:64]}"
        elif in_blackout:
            status = "VETO"
            headline = f"MACRO BLACKOUT: {active_ev} (-30m/+15m)"
        elif stance == "RISK_OFF" or liq == "CONTRACTING":
            status = "WARN"
            headline = f"Macro {stance} | Stables {liq} | F&G {fng_val} ({fng_lbl})"
        else:
            chg_7d = float(fund_res.get("stablecoin_7d_change_pct") or 0.0)
            headline = (
                f"Macro {stance} | Stables {liq} ({chg_7d:+.2f}%) | F&G {fng_val} ({fng_lbl})"
            )

        macro_ctx: dict[str, Any] = {
            "macro_stance": stance,
            "intermarket_source": im_res.get("source", "offline_fallback"),
            "is_weekend_closed": bool(im_res.get("is_weekend_closed")),
            "assets": im_res.get("assets", {}),
            "in_blackout": in_blackout,
            "active_event": active_ev,
            "minutes_to_event": cal_res.get("minutes_to_event"),
            "upcoming_events": cal_res.get("upcoming_events", []),
            "liquidity_regime": liq,
            "stablecoin_mcap_usd": fund_res.get("stablecoin_mcap_usd", 0.0),
            "stablecoin_7d_change_pct": fund_res.get("stablecoin_7d_change_pct", 0.0),
            "fear_greed_value": fng_val,
            "fear_greed_label": fng_lbl,
            "fng_is_fallback": bool(fund_res.get("fng_is_fallback", False)),
            "black_swan_active": swan_active,
            "black_swan_reason": swan_reason,
            "updated_at": now.isoformat(),
        }

        hb = AgentHeartbeat(
            agent_id="macro_scout",
            name="1. Macro & Catalyst Scout",
            role="Intermarket, USD News Blackout & Stablecoin Flow",
            status=status,
            headline=headline,
            latency_ms=elapsed_ms,
            last_run_utc=now,
            metrics={
                "macro_stance": stance,
                "in_blackout": in_blackout,
                "liquidity_regime": liq,
                "fear_greed_value": fng_val,
                "black_swan_active": swan_active,
            },
        )
        return macro_ctx, hb
