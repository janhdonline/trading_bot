from __future__ import annotations

import asyncio
import time
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any, Literal

from core.indicators import compute_ema_values
from core.schemas import AgentHeartbeat, FactSheet, TradeDossier
from dashboard.api.sync_worker import ALL_SUPPORTED_PAIRS, LiveSyncWorker
from intelligence.ai_council import AICouncil
from intelligence.fact_builder import FactBuilder
from intelligence.session_filter import SessionFilter


class ScannerBot:
    """Bot 2: 10-Pair MTF/Orderflow Scanner with 2-Stage Zero-LLM Pre-Rank -> #1 Top Pick."""

    def __init__(
        self,
        sync_worker: LiveSyncWorker,
        fact_builder: FactBuilder,
        council: AICouncil,
        session_filter: SessionFilter | None = None,
        plugins_provider: Callable[[], list[tuple[Any, float]]] | None = None,
    ) -> None:
        self.sync_worker = sync_worker
        self.fact_builder = fact_builder
        self.council = council
        self.session_filter = session_filter or SessionFilter()
        self.plugins_provider = plugins_provider or (lambda: [])

    async def run(
        self,
        *,
        macro_context: dict[str, Any] | None = None,
        execution_mode: str = "PAPER",
        equity_usd: float = 10000.0,
        open_risk_pct: float = 0.0,
        now_utc: datetime | None = None,
    ) -> tuple[dict[str, Any], AgentHeartbeat]:
        t0 = time.perf_counter()
        now = now_utc or datetime.now(timezone.utc)
        session = self.session_filter.evaluate(now)
        active_plugins = self.plugins_provider()
        headlines = [str(n.get("title", "")) for n in (self.sync_worker.news or [])]
        is_spot_mode = execution_mode in ("LIVE_SPOT", "BINANCE_TESTNET")

        async def _eval_pair(sym: str) -> tuple[FactSheet, float, dict[str, Any]]:
            snap = self.sync_worker.build_snapshot(sym)
            snap.macro_context = dict(macro_context or {})
            if getattr(self.sync_worker, "live_sync_started", False) and not (
                self.sync_worker.is_symbol_synced(sym)
            ):
                empty_fact = FactSheet(
                    symbol=sym,
                    current_price=0.0,
                    setup_grade="NO_TRADE",
                    recommended_side="NONE",
                    confluence_score=0.0,
                    confluence_passed=False,
                    confluence_reasons=["SYNCING: awaiting live exchange candles"],
                )
                return (
                    empty_fact,
                    -999.0,
                    {
                        "symbol": sym,
                        "price": 0.0,
                        "confluence_score": 0.0,
                        "desk_rank_score": -999.0,
                        "setup_grade": "NO_TRADE",
                        "sync_status": "SYNCING",
                        "recommended_side": "NONE",
                        "pair_edge_tier": "TIER_1",
                        "mtf_alignment": "NEUTRAL",
                        "passed": False,
                        "trigger_price": None,
                        "trigger_distance_pct": 0.0,
                        "crypto_data_stale": True,
                        "latest_bar_range": 0.0,
                        "price_vs_ema20_atr": 0.0,
                    },
                )
            fact = await self.fact_builder.build(
                snap,
                active_plugins,
                raw_headlines=headlines,
                btc_correlation=self.sync_worker.get_btc_correlation(sym),
            )
            rank = float(fact.confluence_score)
            rank += 6.0 if fact.pair_edge_tier == "TIER_1" else -6.0
            rank += float(session.get("score_adjustment") or 0.0)
            if fact.confluence_passed:
                rank += 12.0
            if is_spot_mode:
                if fact.recommended_side == "LONG":
                    rank += 8.0
                elif fact.recommended_side == "SHORT":
                    rank -= 4.0

            fresh = self.sync_worker.get_data_freshness(sym)
            age_sec = fresh.get("age_sec")
            ws_tick_age = fresh.get("ws_tick_age_sec")
            candle_sync_age = fresh.get("candle_sync_age_sec")
            ws_fresh = ws_tick_age is not None and float(ws_tick_age) <= 180.0
            candles_too_old = candle_sync_age is not None and float(candle_sync_age) > 3600.0
            if fresh.get("is_live_data"):
                if ws_fresh and not candles_too_old:
                    is_stale = False
                else:
                    is_stale = bool(age_sec is not None and float(age_sec) > 180.0)
            else:
                is_stale = False
            bars = snap.ohlcv or []
            latest_range = (bars[-1].high - bars[-1].low) if bars else 0.0
            ema20_atr = 0.0
            if len(bars) >= 20 and fact.atr_14 > 0:
                closes = [b.close for b in bars]
                e20 = compute_ema_values(closes, 20)[-1]
                ema20_atr = round((snap.price - e20) / fact.atr_14, 3)

            row = {
                "symbol": sym,
                "price": round(snap.price, 4),
                "confluence_score": round(fact.confluence_score, 1),
                "desk_rank_score": round(rank, 2),
                "setup_grade": fact.setup_grade,
                "sync_status": "LIVE",
                "recommended_side": fact.recommended_side,
                "pair_edge_tier": fact.pair_edge_tier,
                "mtf_alignment": fact.mtf_alignment,
                "passed": fact.confluence_passed,
                "trigger_price": fact.trigger_price,
                "trigger_distance_pct": fact.trigger_distance_pct,
                "crypto_data_stale": is_stale,
                "latest_bar_range": round(latest_range, 4),
                "price_vs_ema20_atr": ema20_atr,
            }
            return fact, rank, row

        # Stage 1: Deterministic 10-pair pre-rank (Zero LLM Cost)
        evaluated = list(
            await asyncio.gather(*[_eval_pair(sym) for sym in ALL_SUPPORTED_PAIRS])
        )
        evaluated.sort(key=lambda x: x[1], reverse=True)
        top_fact, _top_rank, top_meta = evaluated[0]
        ranked_rows = [x[2] for x in evaluated]

        # Stage 2: Full Dossier evaluation ONLY on #1 Top Pick (skip if still SYNCING)
        if top_meta.get("sync_status") == "SYNCING":
            dossier = TradeDossier(
                symbol=top_fact.symbol,
                action="NO_TRADE",
                side="NONE",
                setup_grade="NO_TRADE",
                entry_price=0.0,
                stop_loss=0.0,
                take_profit_1=0.0,
                take_profit_2=0.0,
                rationale="SYNCING: waiting for live exchange candles before computing Entry/SL.",
            )
        else:
            dossier = await self.council.evaluate(
                top_fact,
                equity_usd=equity_usd,
                current_open_risk_pct=open_risk_pct,
                pair_correlations=self.sync_worker.get_symbol_correlations(top_fact.symbol),
            )
        dossier.macro_context = dict(macro_context or {})

        elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        status: Literal["OK", "WARN", "VETO", "ERROR", "IDLE"] = (
            "WARN" if session.get("is_weekend_chop") else "OK"
        )
        headline = (
            f"#1 {top_fact.symbol} ({top_fact.setup_grade} · {top_fact.confluence_score:.0f}/100 "
            f"· {top_fact.recommended_side}) | {session['session_name']}"
        )

        bundle: dict[str, Any] = {
            "top_symbol": top_fact.symbol,
            "fact": top_fact,
            "dossier": dossier,
            "top_meta": top_meta,
            "ranked_candidates": ranked_rows,
            "session": session,
            "crypto_data_stale": bool(top_meta["crypto_data_stale"]),
            "latest_bar_range": float(top_meta["latest_bar_range"]),
            "price_vs_ema20_atr": float(top_meta["price_vs_ema20_atr"]),
        }
        hb = AgentHeartbeat(
            agent_id="scanner_bot",
            name="2. Structure & Orderflow Scanner",
            role="10-Pair Pre-Rank, Killzone Filter & #1 Top Pick",
            status=status,
            headline=headline,
            latency_ms=elapsed_ms,
            last_run_utc=now,
            metrics={
                "top_symbol": top_fact.symbol,
                "score": top_fact.confluence_score,
                "setup_grade": top_fact.setup_grade,
                "session": session["session_name"],
            },
        )
        return bundle, hb
