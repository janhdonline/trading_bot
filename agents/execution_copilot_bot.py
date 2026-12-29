from __future__ import annotations

import asyncio
import math
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Literal

from agents.chief_desk_agent import ChiefDeskAgent
from agents.macro_scout_bot import MacroScoutBot
from agents.risk_psych_guardian_bot import RiskPsychGuardianBot
from agents.scanner_bot import ScannerBot
from core.db import db_session
from core.schemas import AgentHeartbeat, ProDecisionBrief
from dashboard.api.sync_worker import LiveSyncWorker
from intelligence.knowledge_base import KnowledgeBase
from intelligence.session_filter import format_bst


def _parse_iso(raw: str | None) -> datetime | None:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


class ExecutionCopilotBot:
    """Bot 5: Desk Orchestrator, 4h Advisory Time-Stop, Weekly Audit & Live Readiness Meter."""

    def __init__(
        self,
        *,
        macro_scout: MacroScoutBot,
        scanner: ScannerBot,
        guardian: RiskPsychGuardianBot,
        chief: ChiefDeskAgent,
        kb: KnowledgeBase,
        sync_worker: LiveSyncWorker,
    ) -> None:
        self.macro_scout = macro_scout
        self.scanner = scanner
        self.guardian = guardian
        self.chief = chief
        self.kb = kb
        self.sync_worker = sync_worker
        self.latest_brief: ProDecisionBrief | None = None
        self.latest_ranked_candidates: list[dict[str, Any]] = []
        self.latest_macro_context: dict[str, Any] = {}
        self._bg_task: asyncio.Task[Any] | None = None

    def build_active_trade_advisories(
        self,
        open_positions: list[dict[str, Any]],
        *,
        top_side: str = "NONE",
        top_symbol: str = "",
        now_utc: datetime | None = None,
    ) -> list[dict[str, Any]]:
        now = now_utc or datetime.now(timezone.utc)
        advisories: list[dict[str, Any]] = []
        for p in open_positions:
            sym = str(p.get("symbol") or "")
            side = str(p.get("side") or "LONG").upper()
            upnl_pct = float(p.get("unrealized_pnl_pct") or 0.0)
            tp1_hit = bool(p.get("tp1_hit"))
            opened_dt = _parse_iso(p.get("opened_at"))
            age_hr = ((now - opened_dt).total_seconds() / 3600.0) if opened_dt else 0.0

            if age_hr >= 4.0 and not tp1_hit and abs(upnl_pct) < 0.35:
                advisories.append(
                    {
                        "position_id": p.get("id"),
                        "symbol": sym,
                        "code": "TIME_STOP_4H_ADVISORY",
                        "message": (
                            f"{sym} open {age_hr:.1f}h with flat PnL ({upnl_pct:+.2f}%) — "
                            f"4h Time-Stop advisory: consider tightening SL to BE or exiting."
                        ),
                    }
                )
            if tp1_hit:
                advisories.append(
                    {
                        "position_id": p.get("id"),
                        "symbol": sym,
                        "code": "RUNNER_ACTIVE_BE_PLUS",
                        "message": f"{sym} TP1 banked & SL locked at BE+ — trail runner to TP2.",
                    }
                )
            if side == "LONG" and top_side == "SHORT" and (not top_symbol or top_symbol == sym):
                advisories.append(
                    {
                        "position_id": p.get("id"),
                        "symbol": sym,
                        "code": "SPOT_EXIT_WARNING",
                        "message": (
                            f"{sym} Bearish reversal signal active — consider protecting or "
                            f"closing open Spot/Demo LONG."
                        ),
                    }
                )
        return advisories

    async def run_desk_cycle(
        self,
        *,
        execution_mode: str | None = None,
        equity_usd: float = 10000.0,
        now_utc: datetime | None = None,
    ) -> ProDecisionBrief:
        t0 = time.perf_counter()
        now = now_utc or datetime.now(timezone.utc)
        mode = (execution_mode or os.environ.get("EXECUTION_MODE", "PAPER")).strip().upper()
        headlines = [str(n.get("title", "")) for n in (self.sync_worker.news or [])]

        macro_ctx, hb1 = await self.macro_scout.run(headlines=headlines, now_utc=now)
        self.latest_macro_context = macro_ctx

        open_heat = self.kb.get_open_portfolio_heat_pct()
        scan_bundle, hb2 = await self.scanner.run(
            macro_context=macro_ctx,
            execution_mode=mode,
            equity_usd=equity_usd,
            open_risk_pct=open_heat,
            now_utc=now,
        )
        self.latest_ranked_candidates = scan_bundle["ranked_candidates"]

        fact = scan_bundle["fact"]
        dossier = scan_bundle["dossier"]
        guardian_rep, hb3 = self.guardian.run(
            fact=fact,
            dossier=dossier,
            macro_context=macro_ctx,
            session=scan_bundle["session"],
            crypto_data_stale=scan_bundle["crypto_data_stale"],
            latest_bar_range=scan_bundle["latest_bar_range"],
            price_vs_ema20_atr=scan_bundle["price_vs_ema20_atr"],
            current_equity_usd=equity_usd,
            pair_correlations=self.sync_worker.get_symbol_correlations(fact.symbol),
            now_utc=now,
        )

        prices = self.sync_worker.current_prices()
        open_pos = self.kb.list_open_positions(prices)
        advisories = self.build_active_trade_advisories(
            open_pos,
            top_side=dossier.side if dossier.side != "NONE" else fact.recommended_side,
            top_symbol=fact.symbol,
            now_utc=now,
        )

        brief, _hb4 = self.chief.synthesize(
            execution_mode=mode,
            macro_ctx=macro_ctx,
            scan_bundle=scan_bundle,
            guardian_report=guardian_rep,
            heartbeats=[hb1, hb2, hb3],
            advisories=advisories,
            now_utc=now,
        )

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        hb5_status: Literal["OK", "WARN", "VETO", "ERROR", "IDLE"] = (
            "WARN" if advisories else "OK"
        )
        hb5 = AgentHeartbeat(
            agent_id="execution_copilot",
            name="5. Execution, Audit & Journal Co-Pilot",
            role="Co-Pilot Advisories, 4h Time-Stop & Readiness",
            status=hb5_status,
            headline=(
                f"{len(open_pos)} Open | {len(advisories)} Advisories | Mode={mode}"
            ),
            latency_ms=elapsed_ms,
            last_run_utc=now,
            metrics={"open_positions": len(open_pos), "advisories": len(advisories), "mode": mode},
        )
        brief.agent_heartbeats = [*brief.agent_heartbeats, hb5]
        self.latest_brief = brief
        return brief

    def generate_weekly_audit(self, now_utc: datetime | None = None) -> dict[str, Any]:
        now = now_utc or datetime.now(timezone.utc)
        cutoff = now - timedelta(days=7)
        with db_session(self.kb.db_path) as conn:
            rows = conn.execute(
                "SELECT symbol, realized_pnl_usd, fees_paid_usd, closed_at "
                "FROM demo_positions WHERE status LIKE 'CLOSED%'"
            ).fetchall()

        week_rows = []
        for r in rows:
            dt = _parse_iso(r["closed_at"])
            if dt is None or dt >= cutoff:
                week_rows.append(dict(r))

        total = len(week_rows)
        cal = self.kb.get_calibration_stats()
        if total < 5:
            return {
                "status": "COLLECTING_DATA",
                "timestamp_bst": format_bst(now),
                "closed_trades_7d": total,
                "minimum_required": 5,
                "win_rate_pct": 0.0,
                "profit_factor": 0.0,
                "net_pnl_usd": round(
                    sum(float(r.get("realized_pnl_usd") or 0.0) for r in week_rows), 2
                ),
                "fees_paid_usd": round(
                    sum(float(r.get("fees_paid_usd") or 0.0) for r in week_rows), 2
                ),
                "brier_score": cal.get("brier_score"),
                "summary": f"Collecting data ({total}/5 closed trades in last 7d).",
            }

        pnls = [float(r["realized_pnl_usd"] or 0.0) for r in week_rows]
        wins = [p for p in pnls if p > 0]
        losses = [abs(p) for p in pnls if p < 0]
        gross_w = sum(wins)
        gross_l = sum(losses)
        wr = round((len(wins) / float(total)) * 100.0, 1)
        pf = round(gross_w / gross_l, 2) if gross_l > 0 else round(gross_w, 2)
        if not math.isfinite(pf):
            pf = 0.0
        net = round(gross_w - gross_l, 2)
        fees = round(sum(float(r.get("fees_paid_usd") or 0.0) for r in week_rows), 2)
        return {
            "status": "READY",
            "timestamp_bst": format_bst(now),
            "closed_trades_7d": total,
            "minimum_required": 5,
            "win_rate_pct": wr,
            "profit_factor": pf,
            "net_pnl_usd": net,
            "fees_paid_usd": fees,
            "brier_score": cal.get("brier_score"),
            "summary": f"7D Audit: {total} trades | {wr}% WR | PF {pf} | Net ${net:+.2f}",
        }

    def compute_readiness_meter(self, now_utc: datetime | None = None) -> dict[str, Any]:
        now = now_utc or datetime.now(timezone.utc)
        pa = self.kb.get_paper_analytics()
        closed = int(pa.get("closed_trades") or 0)
        wr = float(pa.get("win_rate_pct") or 0.0)
        pf = float(pa.get("profit_factor") or 0.0)
        if not math.isfinite(pf):
            pf = 0.0
        ks_state = self.guardian.risk_engine.kill_switch_state
        ks_ok = ks_state == "ACTIVE"
        disc = self.guardian.discipline_guard.evaluate(now_utc=now)
        no_tilt = not bool(disc.get("in_tilt_cooldown"))

        gates = [
            {
                "label": "Sample Size (>= 5 Closed Paper Trades)",
                "ok": closed >= 5,
                "detail": f"{closed}/5",
            },
            {
                "label": "Paper Win Rate (>= 50%)",
                "ok": closed >= 5 and wr >= 50.0,
                "detail": f"{wr:.1f}%",
            },
            {
                "label": "Paper Profit Factor (>= 1.30)",
                "ok": closed >= 5 and pf >= 1.30,
                "detail": f"{pf:.2f}",
            },
            {
                "label": "Kill-Switch ACTIVE (No Drawdown Lock)",
                "ok": ks_ok,
                "detail": ks_state,
            },
            {
                "label": "Psychology Clear (No 2-Loss Tilt Lock)",
                "ok": no_tilt,
                "detail": "CLEAR" if no_tilt else "TILT_LOCK",
            },
        ]

        if closed < 5:
            score = min(45, closed * 8 + (10 if ks_ok else 0))
            return {
                "status": "COLLECTING_DATA",
                "score": score,
                "ready_for_testnet": closed >= 2 and ks_ok,
                "ready_for_live": False,
                "closed_trades": closed,
                "gates": gates,
                "headline": f"Collecting Paper Sample ({closed}/5 minimum trades before Live Spot)",
            }

        passed_cnt = sum(1 for g in gates if g["ok"])
        score = int(round((passed_cnt / len(gates)) * 100))
        ready_live = passed_cnt == len(gates)
        status = (
            "LIVE_SPOT_READY"
            if ready_live
            else ("TESTNET_READY" if passed_cnt >= 3 else "PAPER_PRACTICE")
        )
        return {
            "status": status,
            "score": score,
            "ready_for_testnet": passed_cnt >= 3,
            "ready_for_live": ready_live,
            "closed_trades": closed,
            "gates": gates,
            "headline": (
                "Cleared for Small-Size Live Spot Co-Pilot"
                if ready_live
                else f"{status} ({passed_cnt}/{len(gates)} gates passed)"
            ),
        }

    def start_background_loop(self, interval_sec: float = 900.0) -> bool:
        """Start 15m autonomous desk refresh loop (strictly disabled during pytest)."""
        in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
        if in_pytest or os.environ.get("QUANT_ENABLE_PRO_DESK", "1") == "0":
            return False
        if self._bg_task is not None and not self._bg_task.done():
            return True
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return False

        async def _runner() -> None:
            while True:
                try:
                    await self.run_desk_cycle()
                except asyncio.CancelledError:
                    break
                except Exception:
                    pass
                await asyncio.sleep(interval_sec)

        self._bg_task = loop.create_task(_runner())
        return True

    def stop_background_loop(self) -> None:
        if self._bg_task is not None and not self._bg_task.done():
            self._bg_task.cancel()
        self._bg_task = None
