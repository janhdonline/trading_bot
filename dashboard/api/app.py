from __future__ import annotations

import asyncio
import csv
import hashlib
import io
import json
import os
import secrets
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

import httpx
from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from agents.chief_desk_agent import ChiefDeskAgent
from agents.execution_copilot_bot import ExecutionCopilotBot
from agents.macro_scout_bot import MacroScoutBot
from agents.risk_psych_guardian_bot import RiskPsychGuardianBot
from agents.scanner_bot import ScannerBot
from connectors.exchanges.binance_live_spot import BinanceLiveSpotBroker
from connectors.exchanges.binance_spot import BinanceSpotDemoExchange
from connectors.exchanges.binance_spot_filters import LivePinGuard
from connectors.exchanges.bybit_demo import BybitDemoExchange
from connectors.exchanges.ws_stream import BinancePublicWSStream
from connectors.integrations_store import IntegrationSettings, IntegrationsStore
from connectors.llm.universal_llm import LLMSettings, UniversalLLMClient
from connectors.macro.econ_calendar import EconomicCalendarFeed
from connectors.macro.fundamental_sentiment_feed import FundamentalSentimentFeed
from connectors.macro.intermarket_feed import IntermarketFeed
from connectors.social.telegram_sync import TelegramSync
from core.registry import ModuleRegistry
from core.risk_engine import RiskEngine
from core.schemas import ProDecisionBrief, TradeDossier
from dashboard.api.sync_worker import (
    ALL_SUPPORTED_PAIRS,
    EXTENDED_PAIRS,
    SUPPORTED_PAIRS,
    LiveSyncWorker,
    compute_overlay_series,
)
from intelligence.ai_council import AICouncil
from intelligence.confluence_gate import ConfluenceGate, get_pair_edge_tier
from intelligence.discipline_guard import DisciplineGuard
from intelligence.fact_builder import FactBuilder
from intelligence.knowledge_base import KnowledgeBase, db_session
from intelligence.paper_broker import (
    PaperBroker,
    apply_entry_friction,
    apply_exit_friction,
    evaluate_spread_fee_drag,
)
from intelligence.session_filter import SessionFilter, format_bst
from plugins.backtest_engine.adapter import run_backtest
from plugins.derivatives_radar.adapter import DerivativesRadarPlugin
from plugins.macro_regime.adapter import MacroRegimePlugin
from plugins.market_structure.adapter import MarketStructurePlugin
from plugins.ml_regime_calibrator.adapter import MLRegimeCalibratorPlugin
from plugins.orderflow_radar.adapter import OrderflowRadarPlugin
from plugins.quantstats_report.adapter import compute_performance_report
from plugins.ta_indicators.adapter import TAIndicatorsPlugin
from research.real_data_lab import fetch_or_load_real_history

security = HTTPBasic(auto_error=False)
_FAILED_ATTEMPTS: dict[str, list[float]] = defaultdict(list)


class AnalyzeRequest(BaseModel):
    symbol: str = "BTC/USDT"
    equity_usd: float = Field(gt=0, default=10000.0)
    risk_pct: float = Field(ge=0.005, le=0.01, default=0.0075)


class OpenPositionRequest(BaseModel):
    symbol: str = "BTC/USDT"
    side: Literal["LONG", "SHORT"] = "LONG"
    equity_usd: float = Field(gt=0, default=10000.0)
    risk_pct: float = Field(ge=0.005, le=0.01, default=0.0075)
    entry_price: float | None = None
    stop_loss: float | None = None
    take_profit_1: float | None = None
    take_profit_2: float | None = None


class ArmOrderRequest(BaseModel):
    symbol: str = "BTC/USDT"
    side: Literal["LONG", "SHORT"] = "LONG"
    trigger_price: float = Field(gt=0)
    stop_loss: float = Field(gt=0)
    take_profit_1: float = Field(gt=0)
    take_profit_2: float | None = None
    invalidation_price: float | None = None
    trigger_condition: Literal["ABOVE", "BELOW"] | None = None
    equity_usd: float = Field(gt=0, default=10000.0)
    risk_pct: float = Field(ge=0.005, le=0.01, default=0.0075)
    note: str = Field(default="", max_length=200)


class ScanRequest(BaseModel):
    scope: Literal["core", "all"] = "core"


class KillSwitchRequest(BaseModel):
    action: Literal["SOFT", "HARD", "RESUME"]
    confirmation: str = ""


class DecisionRequest(BaseModel):
    dossier_id: str | None = None


class WeightRequest(BaseModel):
    weight: float = Field(ge=0.0, le=1.0)


class LLMConfigRequest(BaseModel):
    provider: str = "google_gemini"
    base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    api_key: str = ""
    tier1_model: str = "gemini-4-hydrogen"
    bull_model: str = "gemini-4-hydrogen"
    bear_model: str = "gemini-helium"
    judge_model: str = "gemini-4-hydrogen"


class GeminiNoteRequest(BaseModel):
    verdict_note: str = Field(min_length=2, max_length=1000)


class PriceAlertRequest(BaseModel):
    symbol: str = "BTC/USDT"
    condition: Literal["ABOVE", "BELOW"] = "ABOVE"
    target_price: float = Field(gt=0)
    note: str = Field(default="", max_length=200)


class IntegrationsConfigRequest(BaseModel):
    exchange_provider: str = "bybit_demo"
    bybit_api_key: str = ""
    bybit_api_secret: str = ""
    binance_api_key: str = ""
    binance_api_secret: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


class LiveExecuteRequest(BaseModel):
    pin: str = Field(default="", max_length=64)
    symbol: str | None = None
    dossier_id: str | None = None
    quote_usdt: float | None = Field(default=None, gt=0)
    stop_loss: float | None = Field(default=None, gt=0)
    take_profit_1: float | None = Field(default=None, gt=0)
    take_profit_2: float | None = Field(default=None, gt=0)
    risk_pct: float = Field(ge=0.005, le=0.01, default=0.005)


class PaperResetRequest(BaseModel):
    starting_capital_usd: float = Field(default=50.0, ge=10.0, le=1000000.0)


class BacktestRequest(BaseModel):
    symbol: str = "BTC/USDT"
    equity_usd: float = Field(gt=0, default=10000.0)
    use_real_history: bool = False
    total_bars: int = Field(ge=60, le=4300, default=1500)
    bidirectional: bool = True
    strategy: Literal["s_plus_ultra", "sniper_sweep", "trend_momentum"] = "s_plus_ultra"


ExecMode = Literal["PAPER", "BINANCE_TESTNET", "LIVE_SPOT"]


def normalize_execution_mode(raw: str | None) -> ExecMode:
    """Fail-closed: anything unrecognised resolves to PAPER."""
    v = (raw or "").strip().upper().replace("-", "_")
    if v == "LIVE_SPOT":
        return "LIVE_SPOT"
    if v in ("BINANCE_TESTNET", "TESTNET"):
        return "BINANCE_TESTNET"
    return "PAPER"


def create_app(
    db_path: str | Path | None = None,
    llm_cfg_path: str | Path = "shared_state/llm_config_enc.json",
    integrations_cfg_path: str | Path = "shared_state/integrations_enc.json",
    enable_background_sync: bool | None = None,
    live_transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    resolved_db = db_path or os.environ.get("QUANT_DB_PATH", "shared_state/quant.db")

    from core.firestore_sync import FirestoreSync

    firestore_sync = FirestoreSync(require_restore_first=True)
    if firestore_sync.enabled:
        firestore_sync.restore_into_sqlite(resolved_db)

    kb = KnowledgeBase(db_path=resolved_db, firestore_sync=firestore_sync)
    risk_engine = RiskEngine(db_path=resolved_db, firestore_sync=firestore_sync)
    registry = ModuleRegistry(state_store=kb)
    paper_broker = PaperBroker(
        kb=kb,
        risk_engine=risk_engine,
        starting_equity_usd=10000.0,
        fee_pct_per_side=0.001,
    )
    idempotency_cache: dict[str, float] = {}

    def _enforce_idempotency(action_key: str, ttl_sec: float = 5.0) -> None:
        now_m = time.monotonic()
        expired = [k for k, ts in idempotency_cache.items() if now_m - ts > 60.0]
        for k in expired:
            idempotency_cache.pop(k, None)
        prev = idempotency_cache.get(action_key)
        if prev is not None and (now_m - prev) < ttl_sec:
            raise HTTPException(
                status_code=409,
                detail="Duplicate request blocked (5s idempotency safety guard)",
            )
        idempotency_cache[action_key] = now_m

    llm_client = UniversalLLMClient(config_path=llm_cfg_path, state_store=kb)
    integrations = IntegrationsStore(config_path=integrations_cfg_path, state_store=kb)
    sync_worker = LiveSyncWorker(integrations=integrations, kb=kb)
    ws_stream = BinancePublicWSStream(ALL_SUPPORTED_PAIRS)
    confluence_gate = ConfluenceGate(
        min_score=85.0,
        min_aligned_plugins=4,
        weights=registry.get_weights() or None,
    )
    fact_builder = FactBuilder(knowledge_base=kb, confluence_gate=confluence_gate)
    council = AICouncil(
        llm_client=llm_client,
        risk_engine=risk_engine,
        knowledge_base=kb,
        enforce_confluence_gate=True,
    )

    def _active_plugins() -> list[tuple[Any, float]]:
        enabled_map = {p.module_id: p for p in registry.list_plugins() if p.enabled}
        all_plugins = [
            (TAIndicatorsPlugin(), 3.0),
            (MarketStructurePlugin(), 3.0),
            (OrderflowRadarPlugin(), 3.0),
            (DerivativesRadarPlugin(), 3.0),
            (MacroRegimePlugin(), 3.0),
            (MLRegimeCalibratorPlugin(), 3.0),
        ]
        return [(p, t) for p, t in all_plugins if p.module_id in enabled_map]

    bars_btc = sync_worker.bars_by_symbol["BTC/USDT"]
    state: dict[str, Any] = {
        "symbol": "BTC/USDT",
        "timeframe": "1h",
        "equity_usd": paper_broker.starting_equity_usd,
        "risk_pct": 0.0075,
        "latest_dossier": TradeDossier(symbol="BTC/USDT", entry_price=bars_btc[-1].close),
        "latest_fact": None,
        "latest_regime": "RANGE",
        "plugin_telemetry": {},
        "plugin_details": [],
        "scanner": [],
        "latest_confluence": {
            "score": 0.0,
            "aligned_plugins": 0,
            "total_plugins": 6,
            "mtf_alignment": "NEUTRAL",
            "recommended_side": "NONE",
            "passed": False,
            "reasons": [],
        },
        "last_ws_broker_ts": 0.0,
    }

    triggered_alert_feed: list[dict[str, Any]] = []
    broker_event_feed: list[dict[str, Any]] = []
    sent_tg_keys: dict[str, float] = {}
    tg_poller_holder: dict[str, asyncio.Task[Any] | None] = {"task": None}

    boot_mono = time.monotonic()
    exec_mode = normalize_execution_mode(os.environ.get("EXECUTION_MODE", "PAPER"))
    pin_guard = LivePinGuard()

    def _notify_telegram_bg(dedupe_key: str, html_text: str, cooldown_sec: float = 86400.0) -> None:
        s = integrations.settings
        if not s.telegram_bot_token or not s.telegram_chat_id:
            return
        now = time.time()
        prev = sent_tg_keys.get(dedupe_key, 0.0)
        if now - prev < cooldown_sec:
            return
        sent_tg_keys[dedupe_key] = now
        try:
            loop = asyncio.get_running_loop()
            tg = TelegramSync(s.telegram_bot_token, s.telegram_chat_id)
            loop.create_task(tg.send_alert(html_text))
        except RuntimeError:
            pass

    bn_key, bn_sec = integrations.resolve_binance_credentials()
    live_broker = BinanceLiveSpotBroker(
        kb=kb,
        api_key=bn_key,
        api_secret=bn_sec,
        mode=exec_mode,
        transport=live_transport,
        alert_fn=lambda msg: _notify_telegram_bg(
            f"live:{msg[:28]}", f"<b>LIVE SPOT DESK:</b> {msg}", cooldown_sec=30.0
        ),
    )

    session_filter = SessionFilter()
    discipline_guard = DisciplineGuard(kb=kb)
    macro_scout = MacroScoutBot(
        intermarket=IntermarketFeed(),
        calendar=EconomicCalendarFeed(state_store=kb),
        fundamentals=FundamentalSentimentFeed(),
    )
    scanner_bot = ScannerBot(
        sync_worker=sync_worker,
        fact_builder=fact_builder,
        council=council,
        session_filter=session_filter,
        plugins_provider=_active_plugins,
    )
    guardian_bot = RiskPsychGuardianBot(
        risk_engine=risk_engine,
        discipline_guard=discipline_guard,
        kb=kb,
    )
    chief_agent = ChiefDeskAgent()
    copilot_bot = ExecutionCopilotBot(
        macro_scout=macro_scout,
        scanner=scanner_bot,
        guardian=guardian_bot,
        chief=chief_agent,
        kb=kb,
        sync_worker=sync_worker,
    )

    watchdog_state: dict[str, float] = {
        "last_ws_mono": boot_mono,
        "last_desk_mono": boot_mono,
    }

    def _record_veto_reasons(b: ProDecisionBrief) -> None:
        raw_text = " ".join(
            [
                str(getattr(b, "action", "") or ""),
                str(getattr(b, "veto_reason", "") or ""),
                str(getattr(b, "stand_down_reason", "") or ""),
                " ".join(str(x) for x in (b.four_line_brief or [])),
            ]
        ).upper()
        mac = b.macro_summary or {}
        sess = b.session_summary or {}
        reasons: list[str] = []
        if str(mac.get("macro_stance") or "").upper() == "RISK_OFF" or any(
            k in raw_text for k in ("RISK_OFF", "MACRO", "FOMC", "CPI", "NFP")
        ):
            reasons.append("Macro Risk-Off")
        if any(k in raw_text for k in ("LOW_RR", "R:R", "RISK/REWARD")):
            reasons.append("Low R:R")
        if any(k in raw_text for k in ("SPREAD", "FEE_DRAG", "FEE DRAG")):
            reasons.append("High Spread/Fee")
        if str(sess.get("session_name") or "").upper() == "ASIA_RANGE" or any(
            k in raw_text for k in ("ASIA_RANGE", "CHOP", "LOW_VOLUME")
        ):
            reasons.append("Session Chop")
        if sync_worker.get_btc_macro_bias() == "BEARISH" or "BTC_BEAR" in raw_text:
            reasons.append("BTC Bear Cash Mode")
        if not reasons:
            return
        try:
            stored = json.loads(kb.get_system_state("veto_counts_7d") or "{}")
            if not isinstance(stored, dict):
                stored = {}
        except Exception:
            stored = {}
        today_key = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
        stored = {k: v for k, v in stored.items() if k >= cutoff and isinstance(v, dict)}
        day_map = dict(stored.get(today_key) or {})
        for r in reasons:
            day_map[r] = int(day_map.get(r, 0)) + 1
        stored[today_key] = day_map
        kb.set_system_state("veto_counts_7d", json.dumps(stored))

    def _get_veto_breakdown_7d() -> dict[str, int]:
        totals: dict[str, int] = {
            "Macro Risk-Off": 0,
            "Low R:R": 0,
            "High Spread/Fee": 0,
            "Session Chop": 0,
            "BTC Bear Cash Mode": 0,
        }
        try:
            stored = json.loads(kb.get_system_state("veto_counts_7d") or "{}")
            if not isinstance(stored, dict):
                return totals
        except Exception:
            return totals
        cutoff = (datetime.now(timezone.utc) - timedelta(days=7)).strftime("%Y-%m-%d")
        for day_key, day_map in stored.items():
            if day_key < cutoff or not isinstance(day_map, dict):
                continue
            for label, cnt in day_map.items():
                totals[label] = totals.get(label, 0) + int(cnt or 0)
        return totals

    def _evaluate_live_lock() -> tuple[bool, list[str]]:
        reasons: list[str] = []
        if os.environ.get("K_SERVICE") or os.environ.get("K_REVISION"):
            reasons.append("CLOUD_RUN_SANDBOX")
        pwd_val = os.environ.get("DASHBOARD_PASSWORD") or ""
        if len(pwd_val) < 12 or pwd_val == "apex-demo-2026":
            reasons.append("WEAK_OR_DEFAULT_PASSWORD")
        if os.environ.get("ALLOW_LIVE_EXECUTION", "").strip() != "1":
            reasons.append("ALLOW_LIVE_EXECUTION_NOT_ENABLED")
        if not pin_guard._resolve_expected():
            reasons.append("PIN_NOT_CONFIGURED")
        return (len(reasons) > 0, reasons)

    async def _ensure_pro_brief(force: bool = False) -> ProDecisionBrief:
        if force or copilot_bot.latest_brief is None:
            b = await copilot_bot.run_desk_cycle(
                execution_mode=exec_mode,
                equity_usd=float(state["equity_usd"]),
            )
            watchdog_state["last_desk_mono"] = time.monotonic()
            _record_veto_reasons(b)
            return b
        return copilot_bot.latest_brief

    def _brief_payload(b: ProDecisionBrief) -> dict[str, Any]:
        out = b.model_dump(mode="json")
        lines = [str(x) for x in b.four_line_brief][:4]
        while len(lines) < 4:
            lines.append("—")
        sess = b.session_summary or {}
        mac = b.macro_summary or {}
        out.update(
            {
                "top_symbol": b.top_pick_symbol,
                "brief_lines": lines,
                "spot_short_warning": b.short_spot_warning,
                "session_label": str(sess.get("session_name") or sess.get("killzone") or "—"),
                "macro_stance": str(mac.get("macro_stance") or "NEUTRAL"),
                "btc_macro_bias": sync_worker.get_btc_macro_bias(),
                "starter_core_4": ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT"],
                "brief_age_sec": int(max(0.0, time.monotonic() - watchdog_state["last_desk_mono"])),
            }
        )
        return out

    def _enrich_pending_orders(
        orders: list[dict[str, Any]], prices: dict[str, float]
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for o in orders:
            item = dict(o)
            cur = float(prices.get(str(item["symbol"]), 0.0))
            trig = float(item["trigger_price"])
            item["current_price"] = round(cur, 4) if cur > 0 else None
            item["distance_pct"] = (
                round(((trig - cur) / cur) * 100.0, 2) if cur > 0 else None
            )
            out.append(item)
        return out

    def _push_triggered_alerts(items: list[dict[str, Any]]) -> None:
        if not items:
            return
        triggered_alert_feed.extend(items)
        if len(triggered_alert_feed) > 15:
            del triggered_alert_feed[:-15]
        for doc in items:
            _notify_telegram_bg(
                f"alert:{doc['id']}",
                (
                    f"<b>PRICE ALERT HIT — {doc['symbol']}</b>\n"
                    f"Target {doc['condition']} <code>{doc['target_price']}</code> "
                    f"(Seen: <code>{doc.get('trigger_price_seen')}</code>)"
                ),
            )

    def _push_broker_events(items: list[dict[str, Any]]) -> None:
        if not items:
            return
        broker_event_feed.extend(items)
        if len(broker_event_feed) > 20:
            del broker_event_feed[:-20]
        for ev in items:
            et = str(ev.get("event") or "")
            if et == "PENDING_ORDER_FILLED":
                _notify_telegram_bg(
                    f"ord_fill:{ev.get('order_id')}",
                    (
                        f"<b>ARMED ORDER FILLED — {ev.get('symbol')} {ev.get('side')}</b>\n"
                        f"Entry: <code>{ev.get('entry_price')}</code> | "
                        f"Qty: <code>{ev.get('qty')}</code>"
                    ),
                )
            elif et == "PENDING_ORDER_INVALIDATED":
                _notify_telegram_bg(
                    f"ord_inv:{ev.get('order_id')}",
                    (
                        f"<b>ARMED ORDER INVALIDATED — {ev.get('symbol')} {ev.get('side')}</b>\n"
                        f"Invalidation <code>{ev.get('invalidation_price')}</code> crossed."
                    ),
                )

    def _broker_tick_runner(prices_now: dict[str, float]) -> dict[str, Any]:
        spreads = {s: sp[2] for s, sp in sync_worker.bid_ask_by_symbol.items()}
        corrs = {
            o["symbol"]: sync_worker.get_symbol_correlations(str(o["symbol"]))
            for o in kb.list_pending_orders(status="ARMED")
        }
        res = paper_broker.process_price_ticks(
            prices_now,
            spreads_by_symbol=spreads,
            funding_by_symbol=sync_worker.funding_by_symbol,
            correlations_by_symbol=corrs,
        )
        if res.get("events"):
            _push_broker_events(res["events"])
        return res

    def _tg_callbacks() -> dict[str, Any]:
        def _status() -> str:
            prices = sync_worker.current_prices()
            acc = paper_broker.account_summary(prices)
            armed_cnt = len(kb.list_pending_orders(status="ARMED"))
            open_cnt = len(kb.list_open_positions(prices))
            return (
                f"<b>ApexQuantLab v9.0 PRO DESK</b> | Mode={exec_mode} | "
                f"KS={risk_engine.kill_switch_state}\n"
                f"Equity: ${acc['current_equity_usd']} | Day: {acc['daily_pnl_pct']}%\n"
                f"Heat: {kb.get_open_portfolio_heat_pct()*100:.2f}% / 2.50% | "
                f"Open: {open_cnt} | Armed: {armed_cnt} | {format_bst()}"
            )

        def _scan() -> str:
            top = state["scanner"][:5]
            if not top:
                return "No scan data yet."
            return "\n".join(
                f"{r['symbol']} [{r.get('pair_edge_tier', 'TIER_1')}]: "
                f"{r['confluence_score']}/100 ({r['verdict_hint']})"
                for r in top
            )

        async def _scan10() -> str:
            confluence_gate.weights = registry.get_weights() or confluence_gate.weights
            results = list(
                await asyncio.gather(*[_scan_single_pair(s) for s in ALL_SUPPORTED_PAIRS])
            )
            results.sort(key=lambda r: (r["passed"], r["confluence_score"]), reverse=True)
            state["scanner"] = results
            return "<b>10-Pair Live Scan (Top 5):</b>\n" + "\n".join(
                f"{r['symbol']} [{r['pair_edge_tier']}]: "
                f"{r['confluence_score']}/100 ({r['verdict_hint']})"
                for r in results[:5]
            )

        def _positions() -> str:
            prices = sync_worker.current_prices()
            pos = kb.list_open_positions(prices)
            if not pos:
                return "No open demo positions."
            return "\n".join(
                f"{p['symbol']} {p.get('side', 'LONG')} | Entry {p['entry_price']} | "
                f"SL {p['stop_loss']} | "
                f"PnL: ${p['unrealized_pnl_usd']} ({p['unrealized_pnl_pct']}%)"
                for p in pos
            )

        def _orders() -> str:
            armed = kb.list_pending_orders(status="ARMED")
            if not armed:
                return "No armed trigger orders."
            return "\n".join(
                f"{o['symbol']} {o['side']} ({o['trigger_condition']} {o['trigger_price']}) | "
                f"SL {o['stop_loss']} | TP1 {o['take_profit_1']}"
                for o in armed
            )

        def _lock_be() -> str:
            prices = sync_worker.current_prices()
            pos = kb.list_open_positions(prices)
            if not pos:
                return "No open demo positions to lock BE+."
            locked = 0
            for p in pos:
                sym = str(p["symbol"])
                updated = kb.move_position_sl_to_breakeven(
                    str(p["id"]),
                    mark_price=prices.get(sym),
                    fee_buffer_pct=paper_broker.fee_pct_per_side,
                )
                if updated:
                    locked += 1
            return (
                f"Locked {locked} open position(s) to Breakeven+. "
                f"Heat: {kb.get_open_portfolio_heat_pct()*100:.2f}%."
            )

        async def _kill() -> str:
            risk_engine.trigger_kill_switch("SOFT")
            canceled_note = ""
            if exec_mode != "PAPER" and live_broker.api_key:
                cres = await live_broker.cancel_all_open_orders()
                canceled_note = f" | Canceled Live Orders: {len(cres.get('canceled_symbols', []))}"
            return (
                f"SOFT Kill-Switch activated via Telegram{canceled_note}. "
                f"Type RESUME in Dashboard to clear. ({format_bst()})"
            )

        async def _brief() -> str:
            b = await _ensure_pro_brief(force=True)
            p = _brief_payload(b)
            lines = "\n".join(p["brief_lines"])
            return (
                f"<b>[{b.action}] {b.top_pick_symbol}</b> ({b.timestamp_bst})\n"
                f"{lines}\n"
                f"<i>Early Inv:</i> {b.early_invalidation}"
            )

        async def _macro() -> str:
            b = await _ensure_pro_brief(force=False)
            mc = copilot_bot.latest_macro_context or {}
            sess = session_filter.evaluate()
            return (
                f"<b>Macro &amp; Session Desk</b> ({b.timestamp_bst})\n"
                f"Stance: <b>{mc.get('macro_stance', 'NEUTRAL')}</b> | "
                f"Blackout: <b>{mc.get('in_blackout', False)}</b>\n"
                f"Stables: {mc.get('liquidity_regime', 'FLAT')} "
                f"({float(mc.get('stablecoin_7d_change_pct') or 0.0):+.2f}%) | "
                f"F&amp;G: {mc.get('fear_greed_value', 50)}\n"
                f"Session: {sess.get('session_name', '—')} ({sess.get('killzone', 'NONE')})"
            )

        def _psych() -> str:
            prices = sync_worker.current_prices()
            acc = paper_broker.account_summary(prices)
            d = discipline_guard.evaluate(current_equity_usd=float(acc["current_equity_usd"]))
            return (
                f"<b>Risk &amp; Discipline Guard</b> ({format_bst()})\n"
                f"Trades Today (UTC): {d['trades_today_utc']}/{d['max_trades_per_day']} | "
                f"Tilt Cooldown Left: {d['tilt_cooldown_remaining_min']}m\n"
                f"Tilt Lock: {d['in_tilt_cooldown']} | DD: {d['drawdown_from_peak_pct']}%\n"
                f"Hard Vetoes: {', '.join(d['hard_vetoes']) or 'CLEAR'}"
            )

        async def _agents() -> str:
            b = await _ensure_pro_brief(force=False)
            rows = "\n".join(
                f"• <b>{hb.name}</b> [{hb.status}]: {hb.headline}"
                for hb in b.agent_heartbeats
            )
            return f"<b>5-Agent Desk Heartbeats</b> ({b.timestamp_bst})\n{rows}"

        def _weekly() -> str:
            w = copilot_bot.generate_weekly_audit()
            return f"<b>Weekly Desk Audit</b> ({w['timestamp_bst']})\n{w['summary']}"

        def _live_status() -> str:
            has_k = bool(live_broker.api_key and live_broker.api_secret)
            intents = kb.list_live_intents(limit=5)
            return (
                f"<b>Live Spot Co-Pilot</b> ({format_bst()})\n"
                f"Mode: <b>{exec_mode}</b> | Region OK: <b>{live_broker.region_ok}</b>\n"
                f"Binance Keys: {'CONFIGURED' if has_k else 'NONE'} | "
                f"Recent Intents: {len(intents)}"
            )

        def _decision(action: str, dossier_id: str) -> str:
            d: TradeDossier = state["latest_dossier"]
            sigs = state["latest_fact"].plugin_signals if state.get("latest_fact") else None
            if action == "reject":
                kb.record_decision(
                    d, state["latest_regime"], status="REJECTED_SHADOW", plugin_signals=sigs
                )
                return f"Shadow-rejected {d.symbol} ({dossier_id[:8]})."

            sym = d.symbol
            snap = sync_worker.build_snapshot(sym)
            entry = d.entry_price if d.entry_price > 0 else snap.price
            side: Literal["LONG", "SHORT"] = (
                "SHORT"
                if (d.side == "SHORT" or (d.stop_loss > entry > 0))
                else "LONG"
            )
            is_short = side == "SHORT"
            sl = (
                d.stop_loss
                if d.stop_loss > 0
                and ((is_short and d.stop_loss > entry) or (not is_short and d.stop_loss < entry))
                else entry * (1.02 if is_short else 0.98)
            )
            dist = abs(entry - sl)
            tp1 = (
                d.take_profit_1
                if d.take_profit_1 > 0
                and (
                    (is_short and d.take_profit_1 < entry)
                    or (not is_short and d.take_profit_1 > entry)
                )
                else (max(entry * 0.05, entry - dist * 1.0) if is_short else entry + dist * 1.0)
            )
            tp2 = (
                d.take_profit_2
                if d.take_profit_2 and d.take_profit_2 > 0
                else (max(entry * 0.02, entry - dist * 2.5) if is_short else entry + dist * 2.5)
            )
            open_heat = kb.get_open_portfolio_heat_pct()
            same_dir_risk, open_syms = kb.get_directional_exposure(side)
            verdict = risk_engine.evaluate(
                equity_usd=float(state["equity_usd"]),
                entry_price=entry,
                stop_loss=sl,
                take_profit=tp2,
                spread_pct=snap.spread_pct,
                funding_rate=snap.funding_rate,
                side=side,
                current_open_risk_pct=open_heat,
                same_direction_risk_pct=same_dir_risk,
                symbol=sym,
                open_symbols=open_syms,
                requested_risk_pct=float(state["risk_pct"]),
                pair_correlations=sync_worker.get_symbol_correlations(sym),
                open_same_side_risk_by_symbol=kb.get_same_side_risk_by_symbol(side),
            )
            if not verdict.approved:
                return f"Blocked by RiskEngine: {', '.join(verdict.vetoes)}"

            pos_id = f"tg-{uuid4().hex[:12]}"
            kb.open_demo_position(
                position_id=pos_id,
                symbol=sym,
                side=side,
                entry_price=round(entry, 4),
                stop_loss=round(sl, 4),
                take_profit_1=round(tp1, 4),
                take_profit_2=round(tp2, 4),
                qty=verdict.position_qty,
                notional_usd=verdict.position_size_usd,
                risk_usd=verdict.risk_amount_usd,
                risk_pct=verdict.risk_pct,
            )
            kb.record_decision(
                d, state["latest_regime"], status="APPROVED_DEMO", plugin_signals=sigs
            )
            return (
                f"Opened Demo {side} {sym} @ ${entry:,.4f} | "
                f"Size ${verdict.position_size_usd:,.2f} | SL ${sl:,.4f} | "
                f"TP1 ${tp1:,.4f} / TP2 ${tp2:,.4f} | "
                f"Heat {kb.get_open_portfolio_heat_pct()*100:.2f}%"
            )

        return {
            "get_status_fn": _status,
            "get_scan_fn": _scan,
            "get_scan10_fn": _scan10,
            "get_positions_fn": _positions,
            "get_orders_fn": _orders,
            "lock_be_fn": _lock_be,
            "trigger_kill_fn": _kill,
            "on_decision_fn": _decision,
            "get_brief_fn": _brief,
            "get_macro_fn": _macro,
            "get_psych_fn": _psych,
            "get_agents_fn": _agents,
            "get_weekly_fn": _weekly,
            "get_live_status_fn": _live_status,
        }

    def _on_ws_tick(sym: str, price: float) -> None:
        sync_worker.apply_live_price(sym, price)
        prices_now = sync_worker.current_prices()
        hit = kb.evaluate_price_alerts({sym: price})
        if hit:
            _push_triggered_alerts(hit)
        now = time.time()
        if now - float(state["last_ws_broker_ts"]) >= 1.5:
            state["last_ws_broker_ts"] = now
            _broker_tick_runner(prices_now)

    run_bg = (
        enable_background_sync
        if enable_background_sync is not None
        else os.environ.get("QUANT_ENABLE_BG_SYNC", "0") == "1"
    )

    def _ensure_telegram_poller() -> None:
        old_task = tg_poller_holder["task"]
        if old_task is not None and not old_task.done():
            old_task.cancel()
        tg_poller_holder["task"] = None
        if not run_bg or not integrations.settings.telegram_bot_token:
            return
        try:
            loop = asyncio.get_running_loop()
            tg_poller = TelegramSync(
                integrations.settings.telegram_bot_token,
                integrations.settings.telegram_chat_id,
            )
            tg_poller_holder["task"] = loop.create_task(
                tg_poller.poll_updates_loop(**_tg_callbacks())
            )
        except RuntimeError:
            pass

    async def _autonomous_s_plus_radar_loop() -> None:
        """Periodically scan Core pairs (every 60s) to surface S+ ULTRA setups live."""
        await asyncio.sleep(6.0)
        while True:
            try:
                confluence_gate.weights = registry.get_weights() or confluence_gate.weights
                results = list(
                    await asyncio.gather(*[_scan_single_pair(s) for s in SUPPORTED_PAIRS])
                )
                results.sort(key=lambda r: (r["passed"], r["confluence_score"]), reverse=True)
                state["scanner"] = results
                for r in results:
                    if r.get("setup_grade") == "S+ ULTRA" and r.get("passed"):
                        _notify_telegram_bg(
                            f"splus:{r['symbol']}:{r['recommended_side']}",
                            (
                                f"<b>S+ ULTRA — {r['symbol']} {r['recommended_side']}</b>\n"
                                f"Score: <b>{r['confluence_score']}/100</b> | "
                                f"Price: <code>{r['price']}</code>"
                            ),
                            cooldown_sec=1800.0,
                        )
                hit = kb.evaluate_price_alerts(sync_worker.current_prices())
                if hit:
                    _push_triggered_alerts(hit)
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(60.0)

    async def _live_reconcile_loop() -> None:
        while True:
            try:
                await live_broker.reconcile_positions()
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(30.0)

    async def _heartbeat_watchdog_loop() -> None:
        while True:
            try:
                now_m = time.monotonic()
                ws_age = now_m - watchdog_state["last_ws_mono"]
                desk_age = now_m - watchdog_state["last_desk_mono"]
                if ws_age > 300.0:
                    _notify_telegram_bg(
                        "watchdog:ws",
                        f"<b>WATCHDOG WARNING:</b> Live price feed silent for {int(ws_age)}s.",
                        cooldown_sec=1800.0,
                    )
                if desk_age > 1200.0:
                    _notify_telegram_bg(
                        "watchdog:desk",
                        f"<b>WATCHDOG WARNING:</b> 15m Desk cycle stale for {int(desk_age)}s.",
                        cooldown_sec=1800.0,
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                pass
            await asyncio.sleep(60.0)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        bg_tasks: list[asyncio.Task[Any]] = []
        should_probe_region = (live_transport is not None) or (
            run_bg and not os.environ.get("PYTEST_CURRENT_TEST")
        )
        if should_probe_region:
            try:
                await live_broker.sync_time_and_region(probe_live_url=(exec_mode == "PAPER"))
            except Exception:
                live_broker.region_ok = False
                live_broker.region_status = "UNREACHABLE"
        if run_bg:
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                try:
                    await asyncio.wait_for(sync_worker.sync_all_pairs(), timeout=8.0)
                    watchdog_state["last_ws_mono"] = time.monotonic()
                except Exception:
                    pass
            bg_tasks.append(
                asyncio.create_task(
                    sync_worker.run_loop(
                        lambda: state["symbol"],
                        on_tick_cb=_broker_tick_runner,
                    )
                )
            )
            bg_tasks.append(
                asyncio.create_task(
                    ws_stream.run_forever(_on_ws_tick, on_event=sync_worker.apply_ws_event)
                )
            )
            bg_tasks.append(asyncio.create_task(_autonomous_s_plus_radar_loop()))
            bg_tasks.append(asyncio.create_task(_heartbeat_watchdog_loop()))
            _ensure_telegram_poller()
            if not os.environ.get("PYTEST_CURRENT_TEST"):
                copilot_bot.start_background_loop(900.0)
            if exec_mode != "PAPER" and live_broker.api_key and live_broker.api_secret:
                try:
                    await live_broker.recover_pending_intents()
                except Exception:
                    pass
                bg_tasks.append(asyncio.create_task(_live_reconcile_loop()))
        try:
            yield
        finally:
            copilot_bot.stop_background_loop()
            if tg_poller_holder["task"] is not None:
                tg_poller_holder["task"].cancel()
                bg_tasks.append(tg_poller_holder["task"])
            for t in bg_tasks:
                t.cancel()
            for t in bg_tasks:
                try:
                    await t
                except asyncio.CancelledError:
                    pass

    app = FastAPI(
        title="Agent-Native Modular Quant OS v9.0",
        version="9.0.0",
        lifespan=lifespan,
    )

    def _session_token() -> str:
        pwd = os.environ.get("DASHBOARD_PASSWORD", "")
        if not pwd:
            return ""
        return hashlib.sha256(f"quant-session:{pwd}".encode("utf-8")).hexdigest()

    def require_auth(
        request: Request,
        credentials: HTTPBasicCredentials | None = Depends(security),
    ) -> str:
        expected_pwd = os.environ.get("DASHBOARD_PASSWORD", "")
        cookie_tok = request.cookies.get("quant_session", "")
        if expected_pwd and cookie_tok and secrets.compare_digest(cookie_tok, _session_token()):
            return "admin"

        ip = request.client.host if request.client else "unknown"
        now = time.time()
        _FAILED_ATTEMPTS[ip] = [t for t in _FAILED_ATTEMPTS[ip] if now - t < 60.0]
        if len(_FAILED_ATTEMPTS[ip]) >= 5:
            raise HTTPException(
                status_code=429, detail="Too many failed auth attempts (1m lockout)"
            )

        if not credentials or not expected_pwd:
            _FAILED_ATTEMPTS[ip].append(now)
            raise HTTPException(
                status_code=401,
                detail="Authentication required",
                headers={"WWW-Authenticate": "Basic"},
            )
        if not secrets.compare_digest(credentials.password, expected_pwd):
            _FAILED_ATTEMPTS[ip].append(now)
            raise HTTPException(
                status_code=401,
                detail="Invalid credentials",
                headers={"WWW-Authenticate": "Basic"},
            )
        return credentials.username

    def require_csrf(request: Request) -> None:
        if request.method in ("POST", "PUT", "DELETE"):
            if request.headers.get("X-Requested-With") != "quant-ui":
                raise HTTPException(status_code=403, detail="Missing X-Requested-With: quant-ui")

    @app.middleware("http")
    async def add_security_headers(request: Request, call_next: Any) -> Response:
        resp = await call_next(request)
        resp.headers["Content-Security-Policy"] = (
            "default-src 'self' https://unpkg.com https://fonts.googleapis.com "
            "https://fonts.gstatic.com; "
            "script-src 'self' 'unsafe-inline' https://unpkg.com; "
            "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
            "worker-src 'self'; "
            "img-src 'self' data:;"
        )
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/icon.svg", include_in_schema=False)
    async def pwa_icon() -> Response:
        svg = (
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">'
            '<rect width="512" height="512" rx="112" fill="#020617"/>'
            '<rect x="28" y="28" width="456" height="456" rx="92" fill="#0e1223" '
            'stroke="#3b82f6" stroke-width="12"/>'
            '<g fill="none" stroke-width="24" stroke-linecap="round" stroke-linejoin="round">'
            '<path d="M256 96L96 176l160 80 160-80-160-80z" stroke="#f59e0b"/>'
            '<path d="M96 256l160 80 160-80" stroke="#3b82f6"/>'
            '<path d="M96 336l160 80 160-80" stroke="#22c55e"/>'
            "</g></svg>"
        )
        return Response(content=svg, media_type="image/svg+xml")

    @app.get("/manifest.webmanifest", include_in_schema=False)
    async def pwa_manifest() -> Response:
        manifest = {
            "name": "ApexQuantLab — v9.0 Pro Desk Quant Terminal",
            "short_name": "ApexQuantLab",
            "description": "Autonomous Multi-Agent Quant & Live Spot Co-Pilot Terminal",
            "start_url": "/",
            "display": "standalone",
            "background_color": "#020617",
            "theme_color": "#020617",
            "orientation": "any",
            "icons": [
                {
                    "src": "/icon.svg",
                    "sizes": "192x192 512x512",
                    "type": "image/svg+xml",
                    "purpose": "any maskable",
                }
            ],
        }
        return Response(content=json.dumps(manifest), media_type="application/manifest+json")

    @app.get("/sw.js", include_in_schema=False)
    async def pwa_service_worker() -> Response:
        js = (
            "const CACHE_V9 = 'apex-quant-v9.0.0';\n"
            "const NETWORK_ONLY = ['/api/live/', '/api/pro-brief', '/api/stream', '/api/health'];\n"
            "self.addEventListener('install', () => self.skipWaiting());\n"
            "self.addEventListener('activate', (e) => e.waitUntil(self.clients.claim()));\n"
            "self.addEventListener('fetch', (e) => {\n"
            "  const u = new URL(e.request.url);\n"
            "  if (NETWORK_ONLY.some((p) => u.pathname.startsWith(p))) {\n"
            "    e.respondWith(fetch(e.request));\n"
            "  }\n"
            "});\n"
        )
        return Response(content=js, media_type="application/javascript")

    @app.get("/pro_desk_v9.js", include_in_schema=False)
    async def pro_desk_js() -> Response:
        js_path = Path("dashboard/ui/pro_desk_v9.js")
        return Response(
            content=js_path.read_text(encoding="utf-8"),
            media_type="application/javascript",
        )

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "status": "ok",
            "ok": True,
            "version": "9.0.0",
            "mode": "live_spot_copilot",
            "execution_mode": exec_mode,
            "testnet_plumbing_banner": (
                "TESTNET PLUMBING MODE — Real API/OCO flow test (prices differ from Mainnet)"
                if exec_mode == "BINANCE_TESTNET"
                else None
            ),
            "region_ok": live_broker.region_ok,
            "region_status": live_broker.region_status,
            "uptime_sec": int(time.monotonic() - boot_mono),
            "price_age_sec": int(
                max(
                    0.0,
                    time.time() - sync_worker.last_sync_ts
                    if sync_worker.last_sync_ts > 0
                    else (time.monotonic() - watchdog_state["last_ws_mono"]),
                )
            ),
            "brief_age_sec": int(max(0.0, time.monotonic() - watchdog_state["last_desk_mono"])),
            "data_stale": bool(
                (
                    (time.time() - sync_worker.last_sync_ts) > 60.0
                    if sync_worker.last_sync_ts > 0
                    else False
                )
                or (time.monotonic() - watchdog_state["last_desk_mono"]) > 1200.0
            ),
            "kill_switch": risk_engine.kill_switch_state,
            "ws_connected": ws_stream.connected,
            "ws_source": ws_stream.active_ws_source,
            "ws_pairs_count": len(ws_stream.symbols),
            "cloud_memory_enabled": firestore_sync.enabled,
            "ai_mode": "GEMINI_API" if llm_client.status == "ACTIVE" else "ZERO_API_QUANT_PRO",
            "pwa_enabled": True,
        }

    @app.get("/", response_class=HTMLResponse)
    async def index(_user: str = Depends(require_auth)) -> HTMLResponse:
        ui_path = Path("dashboard/ui/index.html")
        resp = HTMLResponse(ui_path.read_text(encoding="utf-8"))
        resp.set_cookie("quant_session", _session_token(), httponly=True, samesite="lax")
        return resp

    async def _scan_single_pair(sym: str) -> dict[str, Any]:
        snap = sync_worker.build_snapshot(sym)
        fact = await fact_builder.build(
            snap,
            _active_plugins(),
            raw_headlines=[n["title"] for n in sync_worker.news],
            btc_correlation=sync_worker.get_btc_correlation(sym),
        )
        verdict_hint = fact.setup_grade
        if fact.confluence_passed:
            verdict_hint = f"{fact.setup_grade} {fact.recommended_side}"
        return {
            "symbol": sym,
            "price": round(snap.price, 4),
            "change_24h_pct": sync_worker.get_24h_change_pct(sym),
            "sparkline": sync_worker.get_sparkline(sym),
            "confluence_score": fact.confluence_score,
            "aligned_plugins": fact.aligned_plugins,
            "total_plugins": fact.total_plugins,
            "mtf_alignment": fact.mtf_alignment,
            "recommended_side": fact.recommended_side,
            "setup_grade": fact.setup_grade,
            "pair_edge_tier": fact.pair_edge_tier,
            "trigger_price": fact.trigger_price,
            "trigger_distance_pct": fact.trigger_distance_pct,
            "btc_correlation": fact.btc_correlation,
            "regime": fact.regime,
            "rr_ratio": fact.rr_ratio,
            "passed": fact.confluence_passed,
            "verdict_hint": verdict_hint,
        }

    @app.post("/api/scan-all")
    async def scan_all_pairs(
        req: ScanRequest | None = Body(default=None),
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        scope = req.scope if req is not None else "core"
        target_pairs = ALL_SUPPORTED_PAIRS if scope == "all" else SUPPORTED_PAIRS
        if run_bg and scope == "all":
            unsynced = [s for s in EXTENDED_PAIRS if s not in sync_worker.last_sync_by_symbol]
            if unsynced:
                await asyncio.gather(
                    *[sync_worker.sync_once(s) for s in unsynced], return_exceptions=True
                )
        confluence_gate.weights = registry.get_weights() or confluence_gate.weights
        results = list(await asyncio.gather(*[_scan_single_pair(s) for s in target_pairs]))
        results.sort(key=lambda r: (r["passed"], r["confluence_score"]), reverse=True)
        state["scanner"] = results
        return {"scanner": results, "scanned_count": len(results), "scope": scope}

    @app.get("/api/state")
    async def get_state(
        symbol: str | None = None,
        timeframe: str | None = None,
        _user: str = Depends(require_auth),
    ) -> dict[str, Any]:
        sym = symbol if symbol in ALL_SUPPORTED_PAIRS else state["symbol"]
        tf = timeframe if timeframe in ("5m", "15m", "1h", "4h", "1d") else state["timeframe"]
        state["symbol"] = sym
        state["timeframe"] = tf
        if run_bg and sym in EXTENDED_PAIRS and sym not in sync_worker.last_sync_by_symbol:
            try:
                await sync_worker.sync_once(sym)
            except Exception:
                pass

        candles = sync_worker.get_bars(sym, tf)
        indicators = compute_overlay_series(candles)
        dossier: TradeDossier = state["latest_dossier"]
        rows = kb.list_journal(100)
        rets = [
            float(r["outcome_24h_pct"])
            for r in rows
            if r["outcome_24h_pct"] is not None
            and int(r.get("confidence") or 0) > 0
            and r.get("status") != "GEMINI_REVIEWED"
        ]
        cfg_social = registry.load_config().get("connectors", {}).get("social", {})
        telemetry = state["plugin_telemetry"]
        prices = sync_worker.current_prices()

        if not state["scanner"]:
            state["scanner"] = [
                {
                    "symbol": s,
                    "price": round(prices.get(s, 0.0), 4),
                    "change_24h_pct": sync_worker.get_24h_change_pct(s),
                    "sparkline": sync_worker.get_sparkline(s),
                    "confluence_score": 0.0,
                    "aligned_plugins": 0,
                    "total_plugins": 6,
                    "mtf_alignment": "NEUTRAL",
                    "recommended_side": "NONE",
                    "setup_grade": "NO_TRADE",
                    "pair_edge_tier": get_pair_edge_tier(s),
                    "trigger_distance_pct": None,
                    "regime": "RANGE",
                    "rr_ratio": 0.0,
                    "passed": False,
                    "verdict_hint": "SCAN",
                }
                for s in SUPPORTED_PAIRS
            ]
        else:
            for row in state["scanner"]:
                rs = str(row.get("symbol", ""))
                if rs in prices:
                    row["price"] = round(prices[rs], 4)
                    row["change_24h_pct"] = sync_worker.get_24h_change_pct(rs)
                    row["sparkline"] = sync_worker.get_sparkline(rs)

        scan_rows = state["scanner"]
        s_plus_rows = [r for r in scan_rows if r.get("setup_grade") == "S+ ULTRA"]
        actionable_rows = [r for r in scan_rows if r.get("passed")]
        watch_rows = [r for r in scan_rows if r.get("setup_grade") == "WATCHLIST"]
        top_row = scan_rows[0] if scan_rows else None
        if s_plus_rows:
            best = s_plus_rows[0]
            exec_stance = "EXECUTE_S_PLUS"
            exec_headline = (
                f"S+ ULTRA {best['recommended_side']} ACTIVE — {best['symbol']} "
                f"({best['confluence_score']:.0f}/100)"
            )
        elif actionable_rows:
            best = actionable_rows[0]
            exec_stance = "EXECUTE_A_PLUS"
            exec_headline = (
                f"{best['setup_grade']} {best['recommended_side']} READY — {best['symbol']} "
                f"({best['confluence_score']:.0f}/100)"
            )
        elif watch_rows:
            best = watch_rows[0]
            exec_stance = "WATCHLIST"
            exec_headline = (
                f"WAIT — {len(watch_rows)} Watchlist Pair(s) "
                f"(Closest: {best['symbol']} {best['confluence_score']:.0f}/100)"
            )
        else:
            top_hint = (
                f" | Top: {top_row['symbol']} ({top_row['confluence_score']:.0f}/100)"
                if top_row and top_row.get("confluence_score", 0) > 0
                else " — Tap Scan Core 5 or Scan All 10 for live grading"
            )
            exec_stance = "CASH"
            exec_headline = f"STAY IN CASH — 0 S+ ULTRA Setups Active{top_hint}"

        freshness = sync_worker.get_data_freshness(
            sym,
            timeframe=tf,
            ws_connected=ws_stream.connected,
            ws_source=ws_stream.active_ws_source,
        )
        ticker_24h = sync_worker.get_ticker_24h(sym)
        plugin_attr = kb.get_plugin_attribution()
        attr_by_id = {a["module_id"]: a for a in plugin_attr}

        return {
            "version": "9.0.0",
            "execution_mode": exec_mode,
            "region_ok": live_broker.region_ok,
            "pro_brief": (
                _brief_payload(copilot_bot.latest_brief)
                if copilot_bot.latest_brief is not None
                else None
            ),
            "symbol": sym,
            "timeframe": tf,
            "change_24h_pct": ticker_24h["change_24h_pct"],
            "ticker_24h": ticker_24h,
            "data_freshness": freshness,
            "btc_macro_bias": sync_worker.get_btc_macro_bias(),
            "btc_correlation": sync_worker.get_btc_correlation(sym),
            "peer_correlations": sync_worker.get_symbol_correlations(sym),
            "oi_delta_pct": sync_worker.oi_delta_by_symbol.get(sym, 0.0),
            "retail_long_ratio": sync_worker.retail_long_by_symbol.get(sym, 0.5),
            "bybit_mark_price": sync_worker.bybit_mark_by_symbol.get(sym, 0.0),
            "exchange_basis_pct": sync_worker.basis_pct_by_symbol.get(sym, 0.0),
            "pair_edge_tier": get_pair_edge_tier(sym),
            "cloud_memory_enabled": firestore_sync.enabled,
            "ai_mode": "GEMINI_API" if llm_client.status == "ACTIVE" else "ZERO_API_QUANT_PRO",
            "executive_summary": {
                "stance": exec_stance,
                "headline": exec_headline,
                "s_plus_count": len(s_plus_rows),
                "actionable_count": len(actionable_rows),
                "watchlist_count": len(watch_rows),
            },
            "equity_usd": state["equity_usd"],
            "risk_pct": state["risk_pct"],
            "account": paper_broker.account_summary(prices),
            "portfolio_heat_pct": kb.get_open_portfolio_heat_pct(),
            "max_portfolio_heat_pct": risk_engine.limits.max_portfolio_heat_pct,
            "open_positions": kb.list_open_positions(prices),
            "pending_orders": _enrich_pending_orders(kb.list_pending_orders(limit=40), prices),
            "alerts": kb.list_price_alerts(40),
            "paper_analytics": kb.get_paper_analytics(),
            "supported_pairs": SUPPORTED_PAIRS,
            "extended_pairs": EXTENDED_PAIRS,
            "all_pairs": ALL_SUPPORTED_PAIRS,
            "scanner": state["scanner"],
            "sync_source": sync_worker.sync_source,
            "ws_connected": ws_stream.connected,
            "ws_source": ws_stream.active_ws_source,
            "ws_tick_count": ws_stream.tick_count,
            "kill_switch": risk_engine.kill_switch_state,
            "ai_status": llm_client.status,
            "orderbook_imbalance": sync_worker.imbalance_by_symbol.get(sym, 0.0),
            "cvd_delta": sync_worker.cvd_by_symbol.get(sym, 0.0),
            "orderbook_levels": sync_worker.get_orderbook_levels(sym),
            "confluence": state["latest_confluence"],
            "calibration": kb.get_calibration_stats(),
            "macro_events": risk_engine.upcoming_macro_events(),
            "feed_status": {
                "crypto_rss": bool(cfg_social.get("crypto_rss", {}).get("enabled", True)),
                "cryptopanic": bool(cfg_social.get("cryptopanic", {}).get("enabled", False)),
                "reddit_rss": bool(cfg_social.get("reddit_rss", {}).get("enabled", False)),
            },
            "candles": [b.model_dump() for b in candles],
            "indicators": indicators,
            "volume_profile": indicators.get("volume_profile", {}),
            "fvg_zones": indicators.get("fvg_zones", []),
            "sr_levels": indicators.get("sr_levels", {}),
            "signal_markers": indicators.get("signal_markers", []),
            "dossier": dossier.model_dump(mode="json"),
            "plugin_details": state["plugin_details"],
            "plugin_attribution": plugin_attr,
            "plugins": [
                {
                    "module_id": p.module_id,
                    "enabled": p.enabled,
                    "weight": p.weight,
                    "why_it_exists": p.manifest.get("why_it_exists", ""),
                    "latency_ms": telemetry.get(p.module_id, {}).get("latency_ms"),
                    "ok": telemetry.get(p.module_id, {}).get("ok", True),
                    "empirical_hit_rate_pct": attr_by_id.get(p.module_id, {}).get("hit_rate_pct"),
                    "empirical_samples": attr_by_id.get(p.module_id, {}).get("samples", 0),
                    "suggested_weight": attr_by_id.get(p.module_id, {}).get("suggested_weight"),
                }
                for p in registry.list_plugins()
            ],
            "news": sync_worker.news,
            "journal": rows[:30],
            "quantstats": compute_performance_report(rets),
            "llm_settings": llm_client.get_masked_settings(),
            "integrations": integrations.get_masked(),
        }

    @app.post("/api/sync")
    async def trigger_sync(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        res = await sync_worker.sync_once(state["symbol"])
        prices_now = sync_worker.current_prices()
        hit = kb.evaluate_price_alerts(prices_now)
        if hit:
            _push_triggered_alerts(hit)
        broker_res = _broker_tick_runner(prices_now)
        res["broker_events"] = broker_res["events"]
        res["triggered_alerts"] = hit
        return res

    @app.get("/api/stream")
    async def stream(
        request: Request,
        _user: str = Depends(require_auth),
    ) -> StreamingResponse:
        async def event_gen():
            for _ in range(300):
                if await request.is_disconnected():
                    break
                sym = state["symbol"]
                tf = state["timeframe"]
                bars_tf = sync_worker.get_bars(sym, tf)
                last_bar = bars_tf[-1] if bars_tf else None
                prices_now = sync_worker.current_prices()
                changes_now = {s: sync_worker.get_24h_change_pct(s) for s in ALL_SUPPORTED_PAIRS}
                t24 = sync_worker.get_ticker_24h(sym)
                fresh = sync_worker.get_data_freshness(
                    sym,
                    timeframe=tf,
                    ws_connected=ws_stream.connected,
                    ws_source=ws_stream.active_ws_source,
                )
                open_pnl = [
                    {
                        "id": p["id"],
                        "mark_price": p["mark_price"],
                        "unrealized_pnl_usd": p["unrealized_pnl_usd"],
                        "unrealized_pnl_pct": p["unrealized_pnl_pct"],
                    }
                    for p in kb.list_open_positions(prices_now)
                ]
                active_candle = (
                    {
                        "time": int(last_bar.timestamp // 1000),
                        "open": last_bar.open,
                        "high": last_bar.high,
                        "low": last_bar.low,
                        "close": last_bar.close,
                        "volume": last_bar.volume,
                    }
                    if last_bar
                    else None
                )
                payload = json.dumps(
                    {
                        "symbol": sym,
                        "timeframe": tf,
                        "price": prices_now.get(sym, 0.0),
                        "prices": {k: round(v, 4) for k, v in prices_now.items()},
                        "changes_24h": changes_now,
                        "active_candle": active_candle,
                        "candle_close_sec": fresh["candle_close_sec"],
                        "ticker_24h": t24,
                        "data_freshness": fresh,
                        "open_positions_pnl": open_pnl,
                        "pending_orders_count": len(kb.list_pending_orders(status="ARMED")),
                        "triggered_alerts": triggered_alert_feed[-5:],
                        "order_events": broker_event_feed[-5:],
                        "verdict": state["latest_dossier"].verdict,
                        "side": state["latest_dossier"].side,
                        "kill_switch": risk_engine.kill_switch_state,
                        "sync_source": sync_worker.sync_source,
                        "ws_connected": ws_stream.connected,
                        "ws_source": ws_stream.active_ws_source,
                        "confluence_score": state["latest_confluence"]["score"],
                        "portfolio_heat_pct": kb.get_open_portfolio_heat_pct(),
                    }
                )
                yield f"data: {payload}\n\n"
                await asyncio.sleep(1.0)

        return StreamingResponse(event_gen(), media_type="text/event-stream")

    @app.post("/api/analyze")
    async def analyze(
        req: AnalyzeRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        sym = req.symbol if req.symbol in ALL_SUPPORTED_PAIRS else state["symbol"]
        state["equity_usd"] = req.equity_usd
        state["risk_pct"] = req.risk_pct
        snap = sync_worker.build_snapshot(sym)
        confluence_gate.weights = registry.get_weights() or confluence_gate.weights
        btc_corr = sync_worker.get_btc_correlation(sym)
        pair_corrs = sync_worker.get_symbol_correlations(sym)
        fact = await fact_builder.build(
            snap,
            _active_plugins(),
            raw_headlines=[n["title"] for n in sync_worker.news],
            btc_correlation=btc_corr,
        )
        details: list[dict[str, Any]] = []
        for sig in fact.plugin_signals:
            state["plugin_telemetry"][sig.module_id] = {
                "latency_ms": sig.latency_ms,
                "ok": sig.ok,
            }
            details.append(
                {
                    "module_id": sig.module_id,
                    "score": sig.score,
                    "bias": sig.bias,
                    "summary": sig.summary,
                    "veto_reason": sig.veto_reason,
                    "latency_ms": sig.latency_ms,
                    "ok": sig.ok,
                }
            )
        state["plugin_details"] = details

        open_heat = kb.get_open_portfolio_heat_pct()
        inferred_side: Literal["LONG", "SHORT"] = (
            "SHORT"
            if (fact.recommended_side == "SHORT" or fact.mtf_alignment == "ALIGNED_BEAR")
            else "LONG"
        )
        same_dir_risk, open_syms = kb.get_directional_exposure(inferred_side)
        same_side_by_sym = kb.get_same_side_risk_by_symbol(inferred_side)
        dossier = await council.evaluate(
            fact,
            equity_usd=req.equity_usd,
            current_open_risk_pct=open_heat,
            same_direction_risk_pct=same_dir_risk,
            open_symbols=open_syms,
            pair_correlations=pair_corrs,
            open_same_side_risk_by_symbol=same_side_by_sym,
        )
        eval_side: Literal["LONG", "SHORT"] = (
            "SHORT"
            if (dossier.side == "SHORT" or dossier.stop_loss > dossier.entry_price)
            else "LONG"
        )
        if dossier.entry_price > 0 and dossier.stop_loss > 0 and dossier.take_profit_1 > 0:
            dir_risk, syms = kb.get_directional_exposure(eval_side)
            risk_tp = (
                dossier.take_profit_2
                if (dossier.take_profit_2 is not None and dossier.take_profit_2 > 0)
                else dossier.take_profit_1
            )
            dossier.risk_verdict = risk_engine.evaluate(
                equity_usd=req.equity_usd,
                entry_price=dossier.entry_price,
                stop_loss=dossier.stop_loss,
                take_profit=risk_tp,
                spread_pct=fact.spread_pct,
                funding_rate=fact.funding_rate,
                side=eval_side,
                current_open_risk_pct=open_heat,
                same_direction_risk_pct=dir_risk,
                symbol=sym,
                open_symbols=syms,
                requested_risk_pct=req.risk_pct,
                macro_event_override=fact.macro_event_active,
                pair_correlations=pair_corrs,
                open_same_side_risk_by_symbol=kb.get_same_side_risk_by_symbol(eval_side),
            )

        state["symbol"] = sym
        state["latest_regime"] = fact.regime
        state["latest_fact"] = fact
        state["latest_dossier"] = dossier
        state["latest_confluence"] = {
            "score": fact.confluence_score,
            "aligned_plugins": fact.aligned_plugins,
            "total_plugins": fact.total_plugins,
            "mtf_alignment": fact.mtf_alignment,
            "recommended_side": fact.recommended_side,
            "setup_grade": fact.setup_grade,
            "trigger_price": fact.trigger_price,
            "trigger_distance_pct": fact.trigger_distance_pct,
            "trigger_plan": fact.trigger_plan,
            "pair_edge_tier": fact.pair_edge_tier,
            "checklist_8pt": fact.checklist_8pt,
            "passed": fact.confluence_passed,
            "reasons": fact.confluence_reasons,
        }

        if (
            dossier.verdict in ("A+ BUY ZONE", "A+ SHORT ZONE")
            and integrations.settings.telegram_bot_token
        ):
            tg = TelegramSync(
                integrations.settings.telegram_bot_token,
                integrations.settings.telegram_chat_id,
            )
            await tg.send_copilot_dossier(
                dossier_id=dossier.dossier_id,
                symbol=sym,
                verdict=dossier.verdict,
                entry=dossier.entry_price,
                stop_loss=dossier.stop_loss,
                tp1=dossier.take_profit_1,
                tp2=dossier.take_profit_2,
                rr_ratio=dossier.rr_ratio,
                confluence_score=fact.confluence_score,
            )
        return {
            "dossier": dossier.model_dump(mode="json"),
            "regime": fact.regime,
            "confluence": state["latest_confluence"],
            "plugin_details": details,
        }

    @app.get("/api/dossier-prompt")
    async def get_dossier_prompt(
        symbol: str | None = None,
        _user: str = Depends(require_auth),
    ) -> dict[str, Any]:
        sym = symbol if symbol in ALL_SUPPORTED_PAIRS else state["symbol"]
        fact = state.get("latest_fact")
        dossier: TradeDossier = state["latest_dossier"]
        if fact is None or fact.symbol != sym or dossier.symbol != sym:
            snap = sync_worker.build_snapshot(sym)
            fact = await fact_builder.build(
                snap,
                _active_plugins(),
                raw_headlines=[n["title"] for n in sync_worker.news],
                btc_correlation=sync_worker.get_btc_correlation(sym),
            )
            dossier = await council.evaluate(fact, equity_usd=state["equity_usd"])
            state["latest_fact"] = fact
            state["latest_dossier"] = dossier
        prompt_text = AICouncil.compile_google_ai_pro_prompt(fact, dossier)
        return {
            "ok": True,
            "symbol": sym,
            "setup_grade": dossier.setup_grade,
            "prompt_text": prompt_text,
            "gemini_app_url": "https://gemini.google.com/app",
            "ai_studio_url": "https://aistudio.google.com/prompts/new_chat",
        }

    @app.post("/api/dossier/gemini-note")
    async def save_gemini_note(
        req: GeminiNoteRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        dossier: TradeDossier = state["latest_dossier"]
        clean_note = req.verdict_note.strip()
        dossier.summary = f"{dossier.summary} | [Gemini Pro] {clean_note}"
        rec_id = kb.record_decision(dossier, state["latest_regime"], status="GEMINI_REVIEWED")
        return {"ok": True, "record_id": rec_id, "symbol": dossier.symbol, "note": clean_note}

    @app.post("/api/paper/reset")
    async def reset_paper_account(
        req: PaperResetRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        _enforce_idempotency(f"paper_reset:{req.starting_capital_usd:.2f}")
        res = paper_broker.reset_account(req.starting_capital_usd)
        state["equity_usd"] = paper_broker.starting_equity_usd
        return res

    @app.post("/api/paper/open")
    @app.post("/api/positions/open")
    async def open_position(
        req: OpenPositionRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        sym = req.symbol if req.symbol in ALL_SUPPORTED_PAIRS else state["symbol"]
        snap = sync_worker.build_snapshot(sym)
        dossier: TradeDossier = state["latest_dossier"]
        side: Literal["LONG", "SHORT"] = req.side
        is_short = side == "SHORT"

        ba = sync_worker.bid_ask_by_symbol.get(sym)
        best_bid = ba[0] if ba and ba[0] > 0 else (snap.bid if snap.bid > 0 else None)
        best_ask = ba[1] if ba and ba[1] > 0 else (snap.ask if snap.ask > 0 else None)

        if req.entry_price:
            entry = req.entry_price
        else:
            raw_entry = (
                dossier.entry_price
                if dossier.symbol == sym and dossier.entry_price > 0
                else snap.price
            )
            entry = apply_entry_friction(
                raw_entry, best_ask=best_ask, best_bid=best_bid, side=side
            )

        _enforce_idempotency(f"open:{sym}:{side}:{round(entry, 4)}:{req.risk_pct:.4f}")

        if req.stop_loss:
            sl = req.stop_loss
        elif dossier.symbol == sym and dossier.stop_loss > 0 and (
            (is_short and dossier.stop_loss > entry) or (not is_short and dossier.stop_loss < entry)
        ):
            sl = dossier.stop_loss
        else:
            sl = entry * (1.02 if is_short else 0.98)

        dist = abs(entry - sl)
        if req.take_profit_1:
            tp1 = req.take_profit_1
        elif dossier.symbol == sym and dossier.take_profit_1 > 0 and (
            (is_short and dossier.take_profit_1 < entry)
            or (not is_short and dossier.take_profit_1 > entry)
        ):
            tp1 = dossier.take_profit_1
        else:
            tp1 = max(entry * 0.05, entry - dist * 1.0) if is_short else entry + dist * 1.0

        if req.take_profit_2:
            tp2 = req.take_profit_2
        elif (
            dossier.symbol == sym
            and dossier.take_profit_2 is not None
            and dossier.take_profit_2 > 0
            and (
                (is_short and dossier.take_profit_2 < entry)
                or (not is_short and dossier.take_profit_2 > entry)
            )
        ):
            tp2 = dossier.take_profit_2
        else:
            tp2 = max(entry * 0.02, entry - dist * 2.5) if is_short else entry + dist * 2.5

        fee_drag = evaluate_spread_fee_drag(
            entry_price=entry,
            stop_loss=sl,
            take_profit=tp2,
            spread_pct=snap.spread_pct,
            fee_pct_per_side=paper_broker.fee_pct_per_side,
        )
        if not fee_drag["ok"]:
            raise HTTPException(
                status_code=400,
                detail=f"Blocked: {'; '.join(fee_drag['warnings'])}",
            )

        effective_equity = min(req.equity_usd, paper_broker.starting_equity_usd)
        open_heat = kb.get_open_portfolio_heat_pct()
        same_dir_risk, open_syms = kb.get_directional_exposure(side)
        verdict = risk_engine.evaluate(
            equity_usd=effective_equity,
            entry_price=entry,
            stop_loss=sl,
            take_profit=tp2,
            spread_pct=snap.spread_pct,
            funding_rate=snap.funding_rate,
            side=side,
            current_open_risk_pct=open_heat,
            same_direction_risk_pct=same_dir_risk,
            symbol=sym,
            open_symbols=open_syms,
            requested_risk_pct=req.risk_pct,
            pair_correlations=sync_worker.get_symbol_correlations(sym),
            open_same_side_risk_by_symbol=kb.get_same_side_risk_by_symbol(side),
        )
        if not verdict.approved:
            raise HTTPException(
                status_code=400,
                detail=f"Blocked by RiskEngine: {', '.join(verdict.vetoes)}",
            )

        cash_ok, avail_cash = paper_broker.check_cash_available(
            verdict.position_size_usd, sync_worker.current_prices()
        )
        if not cash_ok:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Insufficient available cash: need ${verdict.position_size_usd:.2f}, "
                    f"available ${avail_cash:.2f}"
                ),
            )

        pos_id = str(uuid4())
        pos = kb.open_demo_position(
            position_id=pos_id,
            symbol=sym,
            side=side,
            entry_price=round(entry, 4),
            stop_loss=round(sl, 4),
            take_profit_1=round(tp1, 4),
            take_profit_2=round(tp2, 4),
            qty=verdict.position_qty,
            notional_usd=verdict.position_size_usd,
            risk_usd=verdict.risk_amount_usd,
            risk_pct=verdict.risk_pct,
        )
        rr = round(abs(tp2 - entry) / dist, 2) if dist > 0 else 0.0
        rec_dossier = TradeDossier(
            dossier_id=pos_id,
            symbol=sym,
            verdict=dossier.verdict,
            side=side,
            confidence=dossier.confidence,
            entry_price=round(entry, 4),
            stop_loss=round(sl, 4),
            take_profit_1=round(tp1, 4),
            take_profit_2=round(tp2, 4),
            rr_ratio=rr,
            summary=f"Demo {side} opened via Co-Pilot ({verdict.risk_pct*100:.2f}% risk)",
            risk_verdict=verdict,
        )
        sigs = state["latest_fact"].plugin_signals if state.get("latest_fact") else None
        kb.record_decision(
            rec_dossier, state["latest_regime"], status="APPROVED_DEMO", plugin_signals=sigs
        )
        return {
            "ok": True,
            "position": pos,
            "fee_drag": fee_drag,
            "portfolio_heat_pct": kb.get_open_portfolio_heat_pct(),
            "account": paper_broker.account_summary(sync_worker.current_prices()),
        }

    @app.post("/api/positions/{position_id}/close")
    async def close_position(
        position_id: str,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        _enforce_idempotency(f"close:{position_id}")
        prices = sync_worker.current_prices()
        open_pos = kb.list_open_positions(prices)
        target = next((p for p in open_pos if p["id"] == position_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Open demo position not found")
        sym = str(target["symbol"])
        side: Literal["LONG", "SHORT"] = (
            "SHORT" if str(target.get("side", "LONG")).upper() == "SHORT" else "LONG"
        )
        ba = sync_worker.bid_ask_by_symbol.get(sym)
        best_bid = ba[0] if ba and ba[0] > 0 else None
        best_ask = ba[1] if ba and ba[1] > 0 else None
        raw_exit = float(prices.get(sym, target["entry_price"]))
        exit_price = apply_exit_friction(
            raw_exit, best_bid=best_bid, best_ask=best_ask, side=side
        )
        closed = kb.close_demo_position(
            position_id, exit_price, fee_pct_per_side=paper_broker.fee_pct_per_side
        )
        return {
            "ok": True,
            "closed": closed,
            "portfolio_heat_pct": kb.get_open_portfolio_heat_pct(),
            "account": paper_broker.account_summary(sync_worker.current_prices()),
        }

    @app.post("/api/positions/{position_id}/breakeven")
    async def move_position_breakeven(
        position_id: str,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        prices = sync_worker.current_prices()
        open_pos = kb.list_open_positions(prices)
        target = next((p for p in open_pos if p["id"] == position_id), None)
        if not target:
            raise HTTPException(status_code=404, detail="Open demo position not found")
        mark_px = float(prices.get(str(target["symbol"]), target["entry_price"]))
        updated = kb.move_position_sl_to_breakeven(
            position_id,
            mark_price=mark_px,
            fee_buffer_pct=paper_broker.fee_pct_per_side,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Open demo position not found")
        return {
            "ok": True,
            "position": updated,
            "portfolio_heat_pct": kb.get_open_portfolio_heat_pct(),
        }

    @app.get("/api/orders/pending")
    async def list_pending_orders_endpoint(_user: str = Depends(require_auth)) -> dict[str, Any]:
        prices = sync_worker.current_prices()
        return {"orders": _enrich_pending_orders(kb.list_pending_orders(limit=40), prices)}

    @app.post("/api/orders/arm")
    async def arm_trigger_order(
        req: ArmOrderRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        sym = req.symbol if req.symbol in ALL_SUPPORTED_PAIRS else state["symbol"]
        _enforce_idempotency(f"arm:{sym}:{req.side}:{round(req.trigger_price, 4)}")
        snap = sync_worker.build_snapshot(sym)
        is_short = req.side == "SHORT"
        if (is_short and req.stop_loss <= req.trigger_price) or (
            not is_short and req.stop_loss >= req.trigger_price
        ):
            raise HTTPException(
                status_code=400,
                detail=f"Invalid stop_loss geometry for {req.side} @ {req.trigger_price}",
            )
        dist = abs(req.trigger_price - req.stop_loss)
        tp2 = (
            req.take_profit_2
            if req.take_profit_2 is not None and req.take_profit_2 > 0
            else (
                max(req.trigger_price * 0.02, req.trigger_price - dist * 2.5)
                if is_short
                else req.trigger_price + dist * 2.5
            )
        )
        effective_equity = min(req.equity_usd, paper_broker.starting_equity_usd)
        open_heat = kb.get_open_portfolio_heat_pct()
        same_dir_risk, open_syms = kb.get_directional_exposure(req.side)
        verdict = risk_engine.evaluate(
            equity_usd=effective_equity,
            entry_price=req.trigger_price,
            stop_loss=req.stop_loss,
            take_profit=tp2,
            spread_pct=snap.spread_pct,
            funding_rate=snap.funding_rate,
            side=req.side,
            current_open_risk_pct=open_heat,
            same_direction_risk_pct=same_dir_risk,
            symbol=sym,
            open_symbols=open_syms,
            requested_risk_pct=req.risk_pct,
            pair_correlations=sync_worker.get_symbol_correlations(sym),
            open_same_side_risk_by_symbol=kb.get_same_side_risk_by_symbol(req.side),
        )
        if not verdict.approved:
            raise HTTPException(
                status_code=400,
                detail=f"Blocked by RiskEngine: {', '.join(verdict.vetoes)}",
            )
        cash_ok, avail_cash = paper_broker.check_cash_available(
            verdict.position_size_usd, sync_worker.current_prices()
        )
        if not cash_ok:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Insufficient available cash to arm: need ${verdict.position_size_usd:.2f}, "
                    f"available ${avail_cash:.2f}"
                ),
            )

        order = kb.create_pending_order(
            symbol=sym,
            side=req.side,
            trigger_price=req.trigger_price,
            stop_loss=req.stop_loss,
            take_profit_1=req.take_profit_1,
            take_profit_2=tp2,
            current_price=snap.price,
            invalidation_price=req.invalidation_price or req.stop_loss,
            trigger_condition=req.trigger_condition,
            equity_usd=effective_equity,
            risk_pct=req.risk_pct,
            note=req.note,
        )
        enriched = _enrich_pending_orders([order], sync_worker.current_prices())[0]
        return {
            "ok": True,
            "order": enriched,
            "account": paper_broker.account_summary(sync_worker.current_prices()),
        }

    @app.delete("/api/orders/{order_id}")
    async def delete_pending_order(
        order_id: str,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        _enforce_idempotency(f"cancel_order:{order_id}")
        ok = kb.cancel_pending_order(order_id, reason="Canceled by user")
        if not ok:
            raise HTTPException(status_code=404, detail="Pending order not found")
        return {"ok": True, "order_id": order_id}

    @app.get("/api/alerts")
    async def list_alerts(_user: str = Depends(require_auth)) -> dict[str, Any]:
        return {"alerts": kb.list_price_alerts(50)}

    @app.post("/api/alerts")
    async def create_alert(
        req: PriceAlertRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        sym = req.symbol if req.symbol in ALL_SUPPORTED_PAIRS else state["symbol"]
        alert = kb.create_price_alert(
            symbol=sym,
            condition=req.condition,
            target_price=req.target_price,
            note=req.note,
        )
        return {"ok": True, "alert": alert}

    @app.delete("/api/alerts/{alert_id}")
    async def delete_alert(
        alert_id: str,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        ok = kb.cancel_price_alert(alert_id)
        if not ok:
            raise HTTPException(status_code=404, detail="Alert not found")
        return {"ok": True, "alert_id": alert_id}

    @app.get("/api/journal/export.csv")
    async def export_journal_csv(_user: str = Depends(require_auth)) -> Response:
        rows = kb.list_journal(500)
        buf = io.StringIO()
        cols = [
            "created_at",
            "symbol",
            "verdict",
            "status",
            "side",
            "regime",
            "entry_price",
            "stop_loss",
            "take_profit_1",
            "rr_ratio",
            "confidence",
            "outcome_1h_pct",
            "outcome_6h_pct",
            "outcome_24h_pct",
            "summary",
        ]
        writer = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)
        return Response(
            content=buf.getvalue(),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="apex_quant_journal.csv"'},
        )

    @app.post("/api/decision/approve")
    async def approve_decision(
        _req: DecisionRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        dossier: TradeDossier = state["latest_dossier"]
        if dossier.risk_verdict and not dossier.risk_verdict.approved:
            raise HTTPException(status_code=400, detail="Cannot approve trade vetoed by RiskEngine")
        sigs = state["latest_fact"].plugin_signals if state.get("latest_fact") else None
        rec_id = kb.record_decision(
            dossier, state["latest_regime"], status="APPROVED_DEMO", plugin_signals=sigs
        )
        return {"ok": True, "record_id": rec_id, "status": "APPROVED_DEMO"}

    @app.post("/api/decision/reject")
    async def reject_decision(
        _req: DecisionRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        dossier: TradeDossier = state["latest_dossier"]
        sigs = state["latest_fact"].plugin_signals if state.get("latest_fact") else None
        rec_id = kb.record_decision(
            dossier, state["latest_regime"], status="REJECTED_SHADOW", plugin_signals=sigs
        )
        return {"ok": True, "record_id": rec_id, "status": "REJECTED_SHADOW"}

    @app.post("/api/journal/evaluate")
    async def evaluate_journal(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        updated = kb.evaluate_pending_outcomes(sync_worker.current_prices())
        return {"ok": True, "updated": updated}

    @app.post("/api/kill-switch")
    async def kill_switch(
        req: KillSwitchRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        _enforce_idempotency(f"kill_switch:{req.action}:{req.confirmation}")
        canceled: list[str] = []
        if req.action in ("SOFT", "HARD"):
            risk_engine.trigger_kill_switch(req.action)
            if exec_mode != "PAPER" and live_broker.api_key:
                cres = await live_broker.cancel_all_open_orders()
                canceled = list(cres.get("canceled_symbols", []))
        else:
            if not risk_engine.resume_kill_switch(req.confirmation):
                raise HTTPException(
                    status_code=400, detail="Type exact RESUME to clear kill-switch"
                )
        return {"kill_switch": risk_engine.kill_switch_state, "canceled_live_symbols": canceled}

    @app.post("/api/plugins/{module_id}/toggle")
    async def toggle_plugin(
        module_id: str,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        plugins = {p.module_id: p for p in registry.list_plugins()}
        if module_id not in plugins:
            raise HTTPException(status_code=404, detail="Plugin not found")
        new_val = not plugins[module_id].enabled
        registry.set_plugin_enabled(module_id, new_val)
        return {"module_id": module_id, "enabled": new_val}

    @app.post("/api/plugins/{module_id}/weight")
    async def update_plugin_weight(
        module_id: str,
        req: WeightRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        plugins = {p.module_id: p for p in registry.list_plugins()}
        if module_id not in plugins:
            raise HTTPException(status_code=404, detail="Plugin not found")
        saved = registry.set_plugin_weight(module_id, req.weight)
        confluence_gate.weights = registry.get_weights() or confluence_gate.weights
        return {"module_id": module_id, "weight": saved}

    @app.get("/api/settings/llm")
    async def get_llm_settings(_user: str = Depends(require_auth)) -> dict[str, Any]:
        return llm_client.get_masked_settings()

    @app.post("/api/settings/llm")
    async def save_llm_settings(
        req: LLMConfigRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        api_key = (
            req.api_key
            if req.api_key and "••••" not in req.api_key
            else llm_client.settings.api_key
        )
        return llm_client.save_and_reload(
            LLMSettings(
                provider=req.provider,
                base_url=req.base_url,
                api_key=api_key,
                tier1_model=req.tier1_model,
                bull_model=req.bull_model,
                bear_model=req.bear_model,
                judge_model=req.judge_model,
            )
        )

    @app.post("/api/settings/llm/reset")
    async def reset_llm_settings(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        return llm_client.save_and_reload(
            LLMSettings(
                provider="google_gemini",
                base_url="https://generativelanguage.googleapis.com/v1beta/openai",
                api_key="",
                tier1_model="gemini-2.5-flash",
                bull_model="gemini-2.5-flash",
                bear_model="gemini-2.5-pro",
                judge_model="gemini-2.5-pro",
            )
        )

    @app.post("/api/settings/llm/test")
    async def test_llm_settings(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        return await llm_client.test_connection()

    @app.post("/api/settings/llm/models")
    async def fetch_llm_models(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        models = await llm_client.fetch_models()
        return {"models": models, "count": len(models)}

    def _effective_max_live_trade_usd() -> float:
        raw = kb.get_system_state("max_live_trade_usd")
        if raw:
            try:
                return max(10.0, min(5000.0, float(raw)))
            except ValueError:
                pass
        return float(os.environ.get("MAX_LIVE_TRADE_USD", "50.0"))

    def _integrations_payload() -> dict[str, Any]:
        out = integrations.get_masked()
        live_locked, lock_reasons = _evaluate_live_lock()
        out.update(
            {
                "live_locked": live_locked,
                "live_lock_reasons": lock_reasons,
                "pin_configured": bool(pin_guard._resolve_expected()),
                "max_live_trade_usd": round(_effective_max_live_trade_usd(), 2),
                "fernet_key_static": bool(
                    (os.environ.get("SETTINGS_MASTER_KEY") or os.environ.get("FERNET_KEY") or "")
                    .strip()
                ),
            }
        )
        return out

    @app.get("/api/settings/integrations")
    async def get_integrations(_user: str = Depends(require_auth)) -> dict[str, Any]:
        return _integrations_payload()

    @app.post("/api/settings/integrations")
    async def save_integrations(
        req: IntegrationsConfigRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        cur = integrations.settings
        new_bn_k = bool(req.binance_api_key and "••••" not in req.binance_api_key)
        new_bn_s = bool(req.binance_api_secret and "••••" not in req.binance_api_secret)
        if new_bn_k or new_bn_s:
            _, lock_reasons = _evaluate_live_lock()
            sandbox_blocks = [
                r
                for r in lock_reasons
                if r
                in (
                    "CLOUD_RUN_SANDBOX",
                    "WEAK_OR_DEFAULT_PASSWORD",
                    "ALLOW_LIVE_EXECUTION_NOT_ENABLED",
                )
            ]
            if sandbox_blocks:
                raise HTTPException(
                    status_code=403,
                    detail=f"LIVE_KEYS_LOCKED_SANDBOX: {', '.join(sandbox_blocks)}",
                )

        b_key = (
            req.bybit_api_key
            if req.bybit_api_key and "••••" not in req.bybit_api_key
            else cur.bybit_api_key
        )
        b_sec = (
            req.bybit_api_secret
            if req.bybit_api_secret and "••••" not in req.bybit_api_secret
            else cur.bybit_api_secret
        )
        bn_k = req.binance_api_key if new_bn_k else cur.binance_api_key
        bn_s = req.binance_api_secret if new_bn_s else cur.binance_api_secret
        tg_tok = (
            req.telegram_bot_token
            if req.telegram_bot_token and "••••" not in req.telegram_bot_token
            else cur.telegram_bot_token
        )
        tg_cid = (
            req.telegram_chat_id.strip()
            if req.telegram_chat_id
            and "*" not in req.telegram_chat_id
            and "••••" not in req.telegram_chat_id
            else cur.telegram_chat_id
        )
        integrations.save_and_reload(
            IntegrationSettings(
                exchange_provider=req.exchange_provider,
                bybit_api_key=b_key,
                bybit_api_secret=b_sec,
                binance_api_key=bn_k,
                binance_api_secret=bn_s,
                telegram_bot_token=tg_tok,
                telegram_chat_id=tg_cid,
            )
        )
        live_broker.configure_credentials(*integrations.resolve_binance_credentials())
        _ensure_telegram_poller()
        return _integrations_payload()

    @app.post("/api/settings/integrations/clear")
    async def clear_integrations(
        payload: dict[str, Any] = Body(default_factory=dict),
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        target = str(payload.get("target") or "all").strip().lower()
        if target not in ("telegram", "demo_exchange", "binance_live", "all"):
            raise HTTPException(status_code=400, detail="Invalid clear target")
        integrations.clear_section(target)
        live_broker.configure_credentials(*integrations.resolve_binance_credentials())
        _ensure_telegram_poller()
        return _integrations_payload()

    @app.post("/api/settings/safety")
    async def save_safety_settings(
        payload: dict[str, Any] = Body(default_factory=dict),
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        if "max_live_trade_usd" in payload:
            try:
                cap = float(payload["max_live_trade_usd"])
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail="Invalid max_live_trade_usd") from exc
            if cap < 10.0 or cap > 5000.0:
                raise HTTPException(
                    status_code=400, detail="Max per-trade cap must be between $10 and $5,000"
                )
            kb.set_system_state("max_live_trade_usd", f"{cap:.2f}")
        return _integrations_payload()

    @app.post("/api/settings/exchange/test")
    async def test_exchange(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        s = integrations.settings
        if s.exchange_provider in ("binance_spot", "binance_spot_testnet"):
            return await BinanceSpotDemoExchange(api_key=s.bybit_api_key).test_connection()
        return await BybitDemoExchange(s.bybit_api_key, s.bybit_api_secret).test_connection()

    @app.post("/api/settings/telegram/test")
    async def test_telegram(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        s = integrations.settings
        return await TelegramSync(s.telegram_bot_token, s.telegram_chat_id).send_alert(
            f"ApexQuantLab v9.2 Final Test Alert (Mode={exec_mode}, {format_bst()})"
        )

    @app.post("/api/telegram/webhook")
    async def telegram_webhook(update: dict[str, Any]) -> dict[str, Any]:
        s = integrations.settings
        tg = TelegramSync(s.telegram_bot_token, s.telegram_chat_id)
        return await tg.handle_update(update, **_tg_callbacks())

    @app.get("/api/pro-brief")
    async def get_pro_brief(
        refresh: bool = False,
        _user: str = Depends(require_auth),
    ) -> dict[str, Any]:
        b = await _ensure_pro_brief(force=refresh)
        return _brief_payload(b)

    @app.get("/api/top-pick")
    async def get_top_pick(_user: str = Depends(require_auth)) -> dict[str, Any]:
        b = await _ensure_pro_brief(force=False)
        ranked = list(copilot_bot.latest_ranked_candidates or [])
        top = (
            ranked[0]
            if ranked
            else {
                "symbol": b.top_pick_symbol,
                "setup_grade": b.setup_grade,
                "confluence_score": b.confluence_score,
            }
        )
        return {
            "top_pick": top,
            "ranked_candidates": ranked,
            "timestamp_bst": b.timestamp_bst,
        }

    @app.get("/api/macro-desk")
    async def get_macro_desk(_user: str = Depends(require_auth)) -> dict[str, Any]:
        await _ensure_pro_brief(force=False)
        mc = dict(copilot_bot.latest_macro_context or {})
        mc["session"] = session_filter.evaluate()
        return mc

    @app.get("/api/agents/status")
    async def get_agents_status(_user: str = Depends(require_auth)) -> dict[str, Any]:
        b = await _ensure_pro_brief(force=False)
        return {
            "agents": [hb.model_dump(mode="json") for hb in b.agent_heartbeats],
            "timestamp_bst": b.timestamp_bst,
        }

    @app.get("/api/audit/weekly")
    async def get_weekly_audit(_user: str = Depends(require_auth)) -> dict[str, Any]:
        return copilot_bot.generate_weekly_audit()

    @app.get("/api/readiness")
    async def get_readiness(_user: str = Depends(require_auth)) -> dict[str, Any]:
        return copilot_bot.compute_readiness_meter()

    def _build_study_diagnostics() -> dict[str, Any]:
        with db_session(kb.db_path) as conn:
            rows = conn.execute(
                """
                SELECT status, realized_pnl_usd, fees_paid_usd, opened_at, closed_at
                FROM demo_positions
                WHERE status NOT IN ('OPEN', 'ARCHIVED')
                ORDER BY COALESCE(closed_at, opened_at) ASC
                """
            ).fetchall()

        closed_trades = len(rows)
        wins = 0
        gross_win = 0.0
        gross_loss = 0.0
        net_pnl = 0.0
        loss_reasons: dict[str, int] = {}
        start_eq = max(1.0, float(paper_broker.starting_equity_usd))
        eq = start_eq
        peak = start_eq
        max_dd_pct = 0.0

        for r in rows:
            pnl = float(r["realized_pnl_usd"] or 0.0)
            net_pnl += pnl
            if pnl > 0:
                wins += 1
                gross_win += pnl
            elif pnl < 0:
                gross_loss += abs(pnl)
                st_lbl = str(r["status"] or "CLOSED_LOSS")
                loss_reasons[st_lbl] = loss_reasons.get(st_lbl, 0) + 1
            eq += pnl
            if eq > peak:
                peak = eq
            dd = ((peak - eq) / peak) * 100.0 if peak > 0 else 0.0
            if dd > max_dd_pct:
                max_dd_pct = dd

        win_rate = round((wins / closed_trades) * 100.0, 2) if closed_trades > 0 else 0.0
        expectancy_usd = round(net_pnl / closed_trades, 4) if closed_trades > 0 else 0.0
        if gross_loss > 0:
            profit_factor = round(gross_win / gross_loss, 2)
        else:
            profit_factor = round(gross_win, 2) if gross_win > 0 else 0.0

        started_raw = kb.get_system_state("paper_study_started_at")
        if not started_raw and rows:
            started_raw = str(rows[0]["opened_at"] or "")
        study_days = 0
        if started_raw:
            try:
                dt0 = datetime.fromisoformat(started_raw.replace("Z", "+00:00"))
                if dt0.tzinfo is None:
                    dt0 = dt0.replace(tzinfo=timezone.utc)
                study_days = max(0, int((datetime.now(timezone.utc) - dt0).days))
            except Exception:
                study_days = 0

        live_locked, lock_reasons = _evaluate_live_lock()
        intents = kb.list_live_intents(limit=50)
        reconciled_cnt = sum(
            1
            for it in intents
            if str(it.get("status") or "").upper() in ("OCO_ACTIVE", "CLOSED", "FILLED")
        )
        tg_ok = bool(
            integrations.settings.telegram_bot_token and integrations.settings.telegram_chat_id
        )
        step1_ok = (
            closed_trades >= 25
            and study_days >= 14
            and net_pnl > 0.0
            and max_dd_pct < 10.0
        )
        step2_ok = tg_ok
        step3_ok = reconciled_cnt >= 2
        step4_ok = not live_locked
        step5_ok = step1_ok and step2_ok and step3_ok and step4_ok and exec_mode == "LIVE_SPOT"

        checklist = [
            {
                "step": 1,
                "label": "$50 Paper Study Passed (>=25 trades, 14+ days, Net PnL > $0, <10% DD)",
                "passed": step1_ok,
                "detail": (
                    f"{closed_trades}/25 trades · {study_days}/14 days · "
                    f"Net ${net_pnl:.2f} · DD {max_dd_pct:.2f}%"
                ),
            },
            {
                "step": 2,
                "label": "Telegram /brief, /kill & Watchdog Verified",
                "passed": step2_ok,
                "detail": "Connected" if tg_ok else "Configure Telegram token & chat_id",
            },
            {
                "step": 3,
                "label": "Binance Spot Testnet Plumbing Passed (>=2 reconciled orders)",
                "passed": step3_ok,
                "detail": f"{reconciled_cnt}/2 reconciled Testnet orders",
            },
            {
                "step": 4,
                "label": "Hardened Host Check (Not Cloud Run, >=12-char Password, PIN, Env Flag)",
                "passed": step4_ok,
                "detail": "Hardened" if step4_ok else ", ".join(lock_reasons),
            },
            {
                "step": 5,
                "label": "Live Spot Unlocked (Default Max $50 Per-Trade Cap)",
                "passed": step5_ok,
                "detail": "LIVE_SPOT Active" if step5_ok else f"Locked ({exec_mode})",
            },
        ]

        return {
            "starting_capital_usd": round(start_eq, 2),
            "closed_trades": closed_trades,
            "min_closed_trades": 25,
            "study_days": study_days,
            "min_study_days": 14,
            "win_rate_pct": win_rate,
            "expectancy_usd": expectancy_usd,
            "profit_factor": profit_factor,
            "fee_adjusted_net_pnl_usd": round(net_pnl, 2),
            "max_drawdown_pct": round(max_dd_pct, 2),
            "veto_breakdown_7d": _get_veto_breakdown_7d(),
            "loss_reasons": loss_reasons,
            "live_locked": live_locked,
            "live_lock_reasons": lock_reasons,
            "launch_checklist": checklist,
        }

    @app.get("/api/study/diagnostics")
    async def get_study_diagnostics(_user: str = Depends(require_auth)) -> dict[str, Any]:
        return _build_study_diagnostics()

    @app.post("/api/study/edge-test-90d")
    async def run_90d_edge_test(
        payload: dict[str, Any] = Body(default_factory=dict),
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        sym = str(payload.get("symbol") or "BTC/USDT")
        if sym not in ALL_SUPPORTED_PAIRS:
            sym = "BTC/USDT"
        bars = sync_worker.bars_by_symbol[sym]
        btc_bars = sync_worker.bars_by_symbol.get("BTC/USDT")
        source = sync_worker.sync_source
        if not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                hist_bars, hist_src = await fetch_or_load_real_history(
                    sym, interval="1h", total_bars=2160
                )
                if len(hist_bars) >= 60:
                    bars = hist_bars
                    source = hist_src
                if sym != "BTC/USDT":
                    btc_hist, _ = await fetch_or_load_real_history(
                        "BTC/USDT", interval="1h", total_bars=2160
                    )
                    if len(btc_hist) >= 200:
                        btc_bars = btc_hist
            except Exception:
                pass
        bt = await run_backtest(
            sym,
            bars,
            equity_usd=float(paper_broker.starting_equity_usd),
            fee_pct_per_side=0.001,
            slippage_pct=0.00025,
            data_source=source,
            bidirectional=False,
            strategy="s_plus_ultra",
            btc_bars=btc_bars,
        )
        trades_sim = int(bt.get("trades_simulated") or 0)
        exp_pct = float(bt.get("expectancy_pct") or 0.0)
        pf = float(bt.get("profit_factor") or 0.0)
        metrics = bt.get("metrics") or {}
        start_eq = float(paper_broker.starting_equity_usd)
        end_eq = float(bt.get("ending_equity_usd") or start_eq)
        net_pnl_usd = round(end_eq - start_eq, 2)
        exp_usd = round(net_pnl_usd / trades_sim, 4) if trades_sim > 0 else 0.0
        edge_proven = bool(trades_sim >= 5 and exp_pct > 0.0 and pf > 1.0)
        return {
            "symbol": sym,
            "data_source": source,
            "bars_tested": int(bt.get("bars_tested") or len(bars)),
            "trades_simulated": trades_sim,
            "win_rate_pct": float(metrics.get("win_rate_pct") or 0.0),
            "expectancy_pct": exp_pct,
            "expectancy_usd": exp_usd,
            "profit_factor": pf,
            "starting_equity_usd": round(start_eq, 2),
            "ending_equity_usd": round(end_eq, 2),
            "fee_adjusted_net_pnl_usd": net_pnl_usd,
            "monte_carlo_p95_dd_pct": float(bt.get("monte_carlo_p95_dd_pct") or 0.0),
            "fee_model": "0.25% round-trip (0.10%/side fee + 0.025%/side slip)",
            "edge_proven": edge_proven,
            "warning": None if edge_proven else "EDGE NOT PROVEN — FIX FILTERS BEFORE LIVE",
        }

    @app.get("/api/live/account")
    async def get_live_account(_user: str = Depends(require_auth)) -> dict[str, Any]:
        masked = integrations.get_masked()
        has_keys = bool(live_broker.api_key and live_broker.api_secret)
        pin_locked, lock_rem = pin_guard.is_locked()
        live_locked, lock_reasons = _evaluate_live_lock()
        balances: dict[str, Any] = {}
        if exec_mode != "PAPER" and has_keys:
            try:
                balances = await live_broker.fetch_account_balances()
            except Exception:
                balances = {}
        return {
            "execution_mode": exec_mode,
            "has_binance_keys": has_keys,
            "binance_api_key_masked": masked.get("binance_api_key", ""),
            "region_ok": live_broker.region_ok,
            "region_status": live_broker.region_status,
            "pin_configured": bool(pin_guard._resolve_expected()),
            "pin_locked": pin_locked,
            "pin_lock_remaining_sec": lock_rem,
            "live_locked": live_locked,
            "live_lock_reasons": lock_reasons,
            "balances": balances,
            "live_intents": kb.list_live_intents(limit=25),
        }

    @app.post("/api/live/execute")
    async def live_execute(
        req: LiveExecuteRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        _, lock_reasons = _evaluate_live_lock()
        is_cloud_run = "CLOUD_RUN_SANDBOX" in lock_reasons
        weak_pwd = "WEAK_OR_DEFAULT_PASSWORD" in lock_reasons
        missing_allow = "ALLOW_LIVE_EXECUTION_NOT_ENABLED" in lock_reasons
        if is_cloud_run or weak_pwd or (exec_mode != "BINANCE_TESTNET" and missing_allow):
            raise HTTPException(
                status_code=403,
                detail=f"LIVE_LOCKED_SANDBOX: {', '.join(lock_reasons)}",
            )

        pin_ok, pin_reason = pin_guard.verify(req.pin)
        if not pin_ok:
            code = 429 if pin_reason == "PIN_LOCKED_15M" else 403
            raise HTTPException(status_code=code, detail=pin_reason)

        if exec_mode == "PAPER":
            raise HTTPException(
                status_code=400,
                detail="EXECUTION_MODE=PAPER blocks live orders (set BINANCE_TESTNET or LIVE_SPOT)",
            )
        if risk_engine.kill_switch_state != "ACTIVE":
            raise HTTPException(
                status_code=400,
                detail=f"Kill-Switch is {risk_engine.kill_switch_state}; live execution blocked",
            )

        b = await _ensure_pro_brief(force=False)
        if req.symbol is None and b.side == "SHORT":
            raise HTTPException(
                status_code=400,
                detail="Spot mode does not support leveraged SHORT entries",
            )

        sym = req.symbol or b.top_pick_symbol
        entry_ref = b.entry_price or sync_worker.current_prices().get(sym, 0.0)
        sl = req.stop_loss if req.stop_loss is not None else (b.stop_loss or entry_ref * 0.98)
        tp1 = (
            req.take_profit_1
            if req.take_profit_1 is not None
            else (b.take_profit_1 or entry_ref * 1.02)
        )
        tp2 = req.take_profit_2 if req.take_profit_2 is not None else b.take_profit_2
        quote_usdt = float(req.quote_usdt if req.quote_usdt is not None else 50.0)
        max_live_cap = float(os.environ.get("MAX_LIVE_TRADE_USD", "50.0"))
        if exec_mode == "LIVE_SPOT" and quote_usdt > max_live_cap:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"Live Spot per-trade cap exceeded "
                    f"(${quote_usdt:.2f} > ${max_live_cap:.2f})"
                ),
            )
        dossier_id = req.dossier_id or b.dossier_id or str(uuid4())

        res = await live_broker.execute_spot_long(
            dossier_id=dossier_id,
            symbol=sym,
            quote_usdt=quote_usdt,
            stop_loss=sl,
            take_profit_1=tp1,
            take_profit_2=tp2,
        )
        if not res.get("ok"):
            raise HTTPException(
                status_code=400,
                detail=str(res.get("error") or res.get("reason") or "Live execution rejected"),
            )
        return res

    @app.post("/api/backtest")
    async def run_backtest_endpoint(
        req: BacktestRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        sym = req.symbol if req.symbol in ALL_SUPPORTED_PAIRS else state["symbol"]
        bars = sync_worker.bars_by_symbol[sym]
        btc_bars = sync_worker.bars_by_symbol.get("BTC/USDT")
        source = sync_worker.sync_source
        if req.use_real_history:
            try:
                hist_bars, hist_src = await fetch_or_load_real_history(
                    sym, interval="1h", total_bars=req.total_bars
                )
                if len(hist_bars) >= 60:
                    bars = hist_bars
                    source = hist_src
                if req.strategy == "s_plus_ultra" and sym != "BTC/USDT":
                    btc_hist, _ = await fetch_or_load_real_history(
                        "BTC/USDT", interval="1h", total_bars=req.total_bars
                    )
                    if len(btc_hist) >= 200:
                        btc_bars = btc_hist
            except Exception:
                pass
        return await run_backtest(
            sym,
            bars,
            equity_usd=req.equity_usd,
            data_source=source,
            bidirectional=req.bidirectional,
            strategy=req.strategy,
            btc_bars=btc_bars if req.strategy == "s_plus_ultra" else None,
        )

    @app.post("/api/backup")
    async def backup_database(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        import shutil
        from datetime import datetime, timezone

        src = Path(resolved_db)
        out_dir = src.parent / "backups"
        out_dir.mkdir(parents=True, exist_ok=True)
        ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        dst = out_dir / f"quant_{ts}.db"
        if src.exists():
            shutil.copy2(src, dst)
        return {"ok": True, "backup_file": str(dst)}

    @app.get("/api/quantstats")
    async def quantstats_summary(_user: str = Depends(require_auth)) -> dict[str, Any]:
        rows = kb.list_journal(100)
        rets = [
            float(r["outcome_24h_pct"])
            for r in rows
            if r["outcome_24h_pct"] is not None
            and int(r.get("confidence") or 0) > 0
            and r.get("status") != "GEMINI_REVIEWED"
        ]
        return compute_performance_report(rets)

    return app


app = create_app()
