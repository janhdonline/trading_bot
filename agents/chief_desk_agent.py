from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Literal

from core.schemas import AgentHeartbeat, FactSheet, ProDecisionBrief, TradeDossier
from intelligence.session_filter import format_bst


class ChiefDeskAgent:
    """Agent 4: Synthesizes Macro, Scanner & Risk into a single ProDecisionBrief."""

    def synthesize(
        self,
        *,
        execution_mode: str = "PAPER",
        macro_ctx: dict[str, Any],
        scan_bundle: dict[str, Any],
        guardian_report: dict[str, Any],
        heartbeats: list[AgentHeartbeat],
        advisories: list[dict[str, Any]],
        now_utc: datetime | None = None,
    ) -> tuple[ProDecisionBrief, AgentHeartbeat]:
        t0 = time.perf_counter()
        now = now_utc or datetime.now(timezone.utc)
        mode_clean: Literal["PAPER", "BINANCE_TESTNET", "LIVE_SPOT"] = (
            "LIVE_SPOT"
            if execution_mode == "LIVE_SPOT"
            else ("BINANCE_TESTNET" if execution_mode == "BINANCE_TESTNET" else "PAPER")
        )

        fact: FactSheet = scan_bundle["fact"]
        dossier: TradeDossier = scan_bundle["dossier"]
        session: dict[str, Any] = scan_bundle.get("session") or {}
        bst_str = str(session.get("timestamp_bst") or format_bst(now))

        hard_vetoes: list[str] = list(guardian_report.get("hard_vetoes") or [])
        soft_downgrades: list[str] = list(guardian_report.get("soft_downgrades") or [])
        disc: dict[str, Any] = guardian_report.get("discipline") or {}
        rec_risk = float(guardian_report.get("recommended_risk_pct") or 0.005)

        grade = dossier.setup_grade if dossier.setup_grade != "NO_TRADE" else fact.setup_grade
        side: Literal["LONG", "SHORT", "NONE"] = (
            dossier.side if dossier.side != "NONE" else fact.recommended_side
        )
        score = float(dossier.confluence_score or fact.confluence_score or 0.0)
        entry = float(dossier.entry_price or fact.price or 0.0)
        trig = dossier.trigger_price or fact.trigger_price
        sl = float(dossier.stop_loss or 0.0)
        tp1 = float(dossier.take_profit_1 or 0.0)
        tp2 = dossier.take_profit_2

        is_spot_mode = mode_clean in ("LIVE_SPOT", "BINANCE_TESTNET")
        short_warning: str | None = None

        actionable_grade = grade in ("S+ ULTRA", "S-TIER", "A+") and fact.confluence_passed
        dd_blocked = bool(disc.get("dd_throttle_active")) and grade not in ("S+ ULTRA", "S-TIER")

        if hard_vetoes or not actionable_grade or dd_blocked or side == "NONE":
            action: Literal["EXECUTE NOW", "ARM TRIGGER", "STAND DOWN"] = "STAND DOWN"
            if side == "SHORT" and is_spot_mode:
                short_warning = (
                    "SHORT setup detected — Binance Spot is Long-Only: treat as Spot Exit / "
                    "Caution warning (no leveraged short)."
                )
        elif side == "SHORT" and is_spot_mode:
            action = "STAND DOWN"
            short_warning = (
                "SHORT setup detected — Binance Spot is Long-Only: treat as Spot Exit / "
                "Caution warning (never opens leveraged shorts)."
            )
        elif soft_downgrades or (
            fact.trigger_distance_pct is not None and abs(float(fact.trigger_distance_pct)) > 0.35
        ):
            action = "ARM TRIGGER"
        else:
            action = "EXECUTE NOW"

        spot_live_actionable = bool(
            side == "LONG" and action in ("EXECUTE NOW", "ARM TRIGGER") and not hard_vetoes
        )
        effective_risk = 0.0 if action == "STAND DOWN" else rec_risk

        if sl > 0 and side == "LONG":
            early_inv = (
                f"1H candle close below ${sl:,.4f} (structural SL) or BTC 1H BOS breakdown "
                f"invalidates LONG thesis immediately."
            )
        elif sl > 0 and side == "SHORT":
            early_inv = (
                f"1H candle close above ${sl:,.4f} (structural SL) invalidates bearish thesis."
            )
        else:
            early_inv = "Wait for 8/8 institutional shields & 4/6 aligned layers before arming."

        macro_stance = str(macro_ctx.get("macro_stance") or "NEUTRAL")
        stables_liq = str(macro_ctx.get("liquidity_regime") or "FLAT")
        sess_name = str(session.get("session_name") or "INTER_SESSION")
        exec_px = trig if (action == "ARM TRIGGER" and trig and trig > 0) else entry
        guard_note = (
            f"Hard Vetoes: {', '.join(hard_vetoes[:3])}"
            if hard_vetoes
            else (
                f"Soft Guards: {', '.join(soft_downgrades[:3])}"
                if soft_downgrades
                else "All Risk & Psychology Shields Clear"
            )
        )

        lines_4 = [
            (
                f"[{action}] #1 {fact.symbol} ({grade} · {score:.0f}/100 · {side}) — "
                f"Mode: {mode_clean}"
            ),
            f"Macro & Session: {macro_stance} | Stables {stables_liq} | {sess_name} ({bst_str})",
            (
                f"Plan: Entry/Trig ${exec_px:,.4f} | SL ${sl:,.4f} | "
                f"TP1 ${tp1:,.4f} (BE+) / TP2 ${(tp2 or tp1):,.4f} | "
                f"Risk {effective_risk*100:.2f}%"
            ),
            f"Guard & Invalidation: {guard_note} — {early_inv}",
        ]

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        hb_status: Literal["OK", "WARN", "VETO", "ERROR", "IDLE"] = (
            "VETO" if hard_vetoes else ("WARN" if (soft_downgrades or short_warning) else "OK")
        )
        hb_chief = AgentHeartbeat(
            agent_id="chief_desk",
            name="4. Chief Quant Desk Agent",
            role="2-Tier Decision Synthesis & 4-Line Executive Brief",
            status=hb_status,
            headline=lines_4[0],
            latency_ms=elapsed_ms,
            last_run_utc=now,
            metrics={"action": action, "top_pick": fact.symbol, "side": side},
        )

        all_hbs = [*heartbeats, hb_chief]
        brief = ProDecisionBrief(
            timestamp_utc=now,
            timestamp_bst=bst_str,
            execution_mode=mode_clean,
            action=action,
            top_pick_symbol=fact.symbol,
            side=side,
            spot_live_actionable=spot_live_actionable,
            short_spot_warning=short_warning,
            setup_grade=grade,
            confluence_score=round(score, 1),
            recommended_risk_pct=effective_risk,
            entry_price=round(entry, 4),
            trigger_price=round(float(trig), 4) if trig else None,
            stop_loss=round(sl, 4),
            take_profit_1=round(tp1, 4),
            take_profit_2=round(float(tp2), 4) if tp2 else None,
            early_invalidation=early_inv,
            four_line_brief=lines_4,
            hard_vetoes=hard_vetoes,
            soft_downgrades=soft_downgrades,
            macro_summary=macro_ctx,
            session_summary=session,
            discipline_summary=disc,
            active_trade_advisories=advisories,
            agent_heartbeats=all_hbs,
            dossier_id=dossier.dossier_id,
        )
        return brief, hb_chief
