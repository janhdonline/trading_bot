from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Literal

from core.risk_engine import RiskEngine
from core.schemas import AgentHeartbeat, FactSheet, TradeDossier
from intelligence.discipline_guard import DisciplineGuard
from intelligence.knowledge_base import KnowledgeBase


class RiskPsychGuardianBot:
    """Bot 3: Enforces 2-Tier Hard Vetoes vs Soft Downgrades, Tilt Lock, 3/Day Cap & DD Cap."""

    def __init__(
        self,
        risk_engine: RiskEngine,
        discipline_guard: DisciplineGuard,
        kb: KnowledgeBase,
    ) -> None:
        self.risk_engine = risk_engine
        self.discipline_guard = discipline_guard
        self.kb = kb

    def run(
        self,
        *,
        fact: FactSheet,
        dossier: TradeDossier,
        macro_context: dict[str, Any],
        session: dict[str, Any],
        crypto_data_stale: bool = False,
        latest_bar_range: float = 0.0,
        price_vs_ema20_atr: float = 0.0,
        current_equity_usd: float = 10000.0,
        pair_correlations: dict[str, float] | None = None,
        now_utc: datetime | None = None,
    ) -> tuple[dict[str, Any], AgentHeartbeat]:
        t0 = time.perf_counter()
        now = now_utc or datetime.now(timezone.utc)

        extra_soft: list[str] = []
        if session.get("soft_downgrade"):
            extra_soft.append(str(session["soft_downgrade"]))
        if str(macro_context.get("macro_stance") or "").upper() == "RISK_OFF":
            extra_soft.append("RISK_OFF")

        disc = self.discipline_guard.evaluate(
            setup_grade=dossier.setup_grade or fact.setup_grade,
            current_equity_usd=current_equity_usd,
            spread_pct=fact.spread_pct,
            atr_14=fact.atr_14,
            latest_bar_range=latest_bar_range,
            price_vs_ema20_atr=price_vs_ema20_atr,
            extra_soft_downgrades=extra_soft,
            now_utc=now,
        )

        hard_vetoes: list[str] = list(disc["hard_vetoes"])
        if self.risk_engine.kill_switch_state != "ACTIVE":
            hard_vetoes.append("VETO_KILL_SWITCH")
        if macro_context.get("in_blackout"):
            hard_vetoes.append("VETO_MACRO_EVENT_WINDOW")
        if macro_context.get("black_swan_active"):
            hard_vetoes.append("BLACK_SWAN_CATALYST")
        if crypto_data_stale:
            hard_vetoes.append("DATA_STALE")

        eval_side: Literal["LONG", "SHORT"] = (
            "SHORT" if (dossier.side == "SHORT" or fact.recommended_side == "SHORT") else "LONG"
        )
        entry = dossier.entry_price if dossier.entry_price > 0 else fact.price
        sl = (
            dossier.stop_loss
            if dossier.stop_loss > 0
            else (entry * 1.02 if eval_side == "SHORT" else entry * 0.98)
        )
        dist = abs(entry - sl)
        tp = (
            dossier.take_profit_2
            if (dossier.take_profit_2 is not None and dossier.take_profit_2 > 0)
            else (
                dossier.take_profit_1
                if dossier.take_profit_1 > 0
                else (entry - dist * 2.5 if eval_side == "SHORT" else entry + dist * 2.5)
            )
        )

        open_heat = self.kb.get_open_portfolio_heat_pct()
        same_dir_risk, open_syms = self.kb.get_directional_exposure(eval_side)
        rec_risk = float(disc["recommended_risk_pct"])

        risk_verdict = self.risk_engine.evaluate(
            equity_usd=current_equity_usd,
            entry_price=entry,
            stop_loss=sl,
            take_profit=tp,
            spread_pct=fact.spread_pct,
            funding_rate=fact.funding_rate,
            side=eval_side,
            current_open_risk_pct=open_heat,
            same_direction_risk_pct=same_dir_risk,
            symbol=fact.symbol,
            open_symbols=open_syms,
            requested_risk_pct=rec_risk,
            now_utc=now,
            macro_event_blackout=bool(macro_context.get("in_blackout")),
            discipline_vetoes=hard_vetoes,
            pair_correlations=pair_correlations,
            open_same_side_risk_by_symbol=self.kb.get_same_side_risk_by_symbol(eval_side),
        )
        for v in risk_verdict.vetoes:
            if v not in hard_vetoes:
                hard_vetoes.append(v)

        soft_downgrades = list(disc["soft_downgrades"])
        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

        status: Literal["OK", "WARN", "VETO", "ERROR", "IDLE"] = "OK"
        if hard_vetoes:
            status = "VETO"
            headline = f"HARD VETO: {', '.join(hard_vetoes[:2])}"
        elif soft_downgrades:
            status = "WARN"
            headline = f"Soft Guard ({', '.join(soft_downgrades[:2])}) -> Risk {rec_risk*100:.2f}%"
        else:
            headline = (
                f"Cleared | Risk {rec_risk*100:.2f}% | "
                f"Trades {disc['trades_today_utc']}/{disc['max_trades_per_day']} | "
                f"Heat {open_heat*100:.2f}%"
            )

        report: dict[str, Any] = {
            "hard_vetoes": hard_vetoes,
            "soft_downgrades": soft_downgrades,
            "recommended_risk_pct": rec_risk,
            "risk_verdict": risk_verdict.model_dump(mode="json"),
            "discipline": disc,
            "portfolio_heat_pct": open_heat,
        }
        hb = AgentHeartbeat(
            agent_id="risk_psych_guardian",
            name="3. Risk & Psychology Guardian",
            role="Tilt Lock, 3/Day Cap, DD Throttle & Cluster Heat",
            status=status,
            headline=headline,
            latency_ms=elapsed_ms,
            last_run_utc=now,
            metrics={
                "hard_vetoes": len(hard_vetoes),
                "soft_downgrades": len(soft_downgrades),
                "recommended_risk_pct": rec_risk,
                "trades_today_utc": disc["trades_today_utc"],
            },
        )
        return report, hb
