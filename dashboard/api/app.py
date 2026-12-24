from __future__ import annotations

import asyncio
import hashlib
import json
import os
import secrets
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel, Field

from connectors.exchanges.binance_spot import BinanceSpotDemoExchange
from connectors.exchanges.bybit_demo import BybitDemoExchange
from connectors.integrations_store import IntegrationSettings, IntegrationsStore
from connectors.llm.universal_llm import LLMSettings, UniversalLLMClient
from connectors.social.telegram_sync import TelegramSync
from core.registry import ModuleRegistry
from core.risk_engine import RiskEngine
from core.schemas import TradeDossier
from dashboard.api.sync_worker import SUPPORTED_PAIRS, LiveSyncWorker
from intelligence.ai_council import AICouncil
from intelligence.confluence_gate import ConfluenceGate
from intelligence.fact_builder import FactBuilder
from intelligence.knowledge_base import KnowledgeBase
from plugins.backtest_engine.adapter import run_backtest
from plugins.derivatives_radar.adapter import DerivativesRadarPlugin
from plugins.macro_regime.adapter import MacroRegimePlugin
from plugins.market_structure.adapter import MarketStructurePlugin
from plugins.ml_regime_calibrator.adapter import MLRegimeCalibratorPlugin
from plugins.orderflow_radar.adapter import OrderflowRadarPlugin
from plugins.quantstats_report.adapter import compute_performance_report
from plugins.ta_indicators.adapter import TAIndicatorsPlugin

security = HTTPBasic(auto_error=False)
_FAILED_ATTEMPTS: dict[str, list[float]] = defaultdict(list)


class AnalyzeRequest(BaseModel):
    symbol: str = "BTC/USDT"
    equity_usd: float = Field(gt=0, default=10000.0)


class KillSwitchRequest(BaseModel):
    action: Literal["SOFT", "HARD", "RESUME"]
    confirmation: str = ""


class DecisionRequest(BaseModel):
    dossier_id: str | None = None


class WeightRequest(BaseModel):
    weight: float = Field(ge=0.0, le=1.0)


class LLMConfigRequest(BaseModel):
    provider: str = "openrouter"
    base_url: str = "https://openrouter.ai/api/v1"
    api_key: str = ""
    tier1_model: str = "openai/gpt-4o-mini"
    bull_model: str = "openai/gpt-4o-mini"
    bear_model: str = "deepseek/deepseek-chat"
    judge_model: str = "openai/gpt-4o-mini"


class IntegrationsConfigRequest(BaseModel):
    exchange_provider: str = "bybit_demo"
    bybit_api_key: str = ""
    bybit_api_secret: str = ""
    telegram_bot_token: str = ""
    telegram_chat_id: str = ""


class BacktestRequest(BaseModel):
    symbol: str = "BTC/USDT"
    equity_usd: float = Field(gt=0, default=10000.0)


def create_app(
    db_path: str | Path | None = None,
    llm_cfg_path: str | Path = "shared_state/llm_config_enc.json",
    integrations_cfg_path: str | Path = "shared_state/integrations_enc.json",
    enable_background_sync: bool | None = None,
) -> FastAPI:
    resolved_db = db_path or os.environ.get("QUANT_DB_PATH", "shared_state/quant.db")

    risk_engine = RiskEngine(db_path=resolved_db)
    registry = ModuleRegistry()
    kb = KnowledgeBase(db_path=resolved_db)
    llm_client = UniversalLLMClient(config_path=llm_cfg_path)
    integrations = IntegrationsStore(config_path=integrations_cfg_path)
    sync_worker = LiveSyncWorker(integrations=integrations, kb=kb)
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

    bars_btc = sync_worker.bars_by_symbol["BTC/USDT"]
    state: dict[str, Any] = {
        "symbol": "BTC/USDT",
        "equity_usd": 10000.0,
        "latest_dossier": TradeDossier(symbol="BTC/USDT", entry_price=bars_btc[-1].close),
        "latest_regime": "RANGE",
        "plugin_telemetry": {},
        "latest_confluence": {
            "score": 0.0,
            "aligned_plugins": 0,
            "total_plugins": 6,
            "mtf_alignment": "NEUTRAL",
            "passed": False,
            "reasons": [],
        },
    }

    run_bg = (
        enable_background_sync
        if enable_background_sync is not None
        else os.environ.get("QUANT_ENABLE_BG_SYNC", "0") == "1"
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        bg_task: asyncio.Task[Any] | None = None
        if run_bg:
            bg_task = asyncio.create_task(sync_worker.run_loop(lambda: state["symbol"]))
        try:
            yield
        finally:
            if bg_task is not None:
                bg_task.cancel()
                try:
                    await bg_task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(
        title="Agent-Native Modular Quant OS v3.1",
        version="3.1.0",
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
            "default-src 'self' https://unpkg.com; "
            "script-src 'self' 'unsafe-inline' https://unpkg.com; "
            "style-src 'self' 'unsafe-inline'; img-src 'self' data:;"
        )
        resp.headers["X-Content-Type-Options"] = "nosniff"
        return resp

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> Response:
        return Response(status_code=204)

    @app.get("/api/health")
    async def health() -> dict[str, Any]:
        return {
            "ok": True,
            "version": "3.1.0",
            "mode": "demo_only",
            "kill_switch": risk_engine.kill_switch_state,
        }

    @app.get("/", response_class=HTMLResponse)
    async def index(_user: str = Depends(require_auth)) -> HTMLResponse:
        ui_path = Path("dashboard/ui/index.html")
        resp = HTMLResponse(ui_path.read_text(encoding="utf-8"))
        resp.set_cookie("quant_session", _session_token(), httponly=True, samesite="lax")
        return resp

    @app.get("/api/state")
    async def get_state(
        symbol: str | None = None,
        _user: str = Depends(require_auth),
    ) -> dict[str, Any]:
        sym = symbol if symbol in SUPPORTED_PAIRS else state["symbol"]
        state["symbol"] = sym
        candles = sync_worker.bars_by_symbol[sym]
        dossier: TradeDossier = state["latest_dossier"]
        rows = kb.list_journal(100)
        rets = [float(r["outcome_24h_pct"]) for r in rows if r["outcome_24h_pct"] is not None]
        cfg_social = registry.load_config().get("connectors", {}).get("social", {})
        telemetry = state["plugin_telemetry"]
        return {
            "symbol": sym,
            "equity_usd": state["equity_usd"],
            "supported_pairs": SUPPORTED_PAIRS,
            "sync_source": sync_worker.sync_source,
            "kill_switch": risk_engine.kill_switch_state,
            "ai_status": llm_client.status,
            "orderbook_imbalance": sync_worker.imbalance_by_symbol.get(sym, 0.0),
            "cvd_delta": sync_worker.cvd_by_symbol.get(sym, 0.0),
            "confluence": state["latest_confluence"],
            "calibration": kb.get_calibration_stats(),
            "macro_events": risk_engine.upcoming_macro_events(),
            "feed_status": {
                "crypto_rss": bool(cfg_social.get("crypto_rss", {}).get("enabled", True)),
                "cryptopanic": bool(cfg_social.get("cryptopanic", {}).get("enabled", False)),
                "reddit_rss": bool(cfg_social.get("reddit_rss", {}).get("enabled", False)),
            },
            "candles": [b.model_dump() for b in candles],
            "dossier": dossier.model_dump(mode="json"),
            "plugins": [
                {
                    "module_id": p.module_id,
                    "enabled": p.enabled,
                    "weight": p.weight,
                    "why_it_exists": p.manifest.get("why_it_exists", ""),
                    "latency_ms": telemetry.get(p.module_id, {}).get("latency_ms"),
                    "ok": telemetry.get(p.module_id, {}).get("ok", True),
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
        return await sync_worker.sync_once(state["symbol"])

    @app.get("/api/stream")
    async def stream(
        request: Request,
        _user: str = Depends(require_auth),
    ) -> StreamingResponse:
        async def event_gen():
            max_ticks = 300
            for _ in range(max_ticks):
                if await request.is_disconnected():
                    break
                sym = state["symbol"]
                bars_now = sync_worker.bars_by_symbol[sym]
                payload = json.dumps(
                    {
                        "symbol": sym,
                        "price": bars_now[-1].close if bars_now else 0.0,
                        "verdict": state["latest_dossier"].verdict,
                        "kill_switch": risk_engine.kill_switch_state,
                        "sync_source": sync_worker.sync_source,
                        "confluence_score": state["latest_confluence"]["score"],
                    }
                )
                yield f"data: {payload}\n\n"
                await asyncio.sleep(2.0)

        return StreamingResponse(event_gen(), media_type="text/event-stream")

    @app.post("/api/analyze")
    async def analyze(
        req: AnalyzeRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        sym = req.symbol if req.symbol in SUPPORTED_PAIRS else state["symbol"]
        state["equity_usd"] = req.equity_usd
        snap = sync_worker.build_snapshot(sym)
        enabled_map = {p.module_id: p for p in registry.list_plugins() if p.enabled}
        confluence_gate.weights = registry.get_weights() or confluence_gate.weights
        all_plugins = [
            (TAIndicatorsPlugin(), 3.0),
            (MarketStructurePlugin(), 3.0),
            (OrderflowRadarPlugin(), 3.0),
            (DerivativesRadarPlugin(), 3.0),
            (MacroRegimePlugin(), 3.0),
            (MLRegimeCalibratorPlugin(), 3.0),
        ]
        active_plugins = [(p, t) for p, t in all_plugins if p.module_id in enabled_map]
        fact = await fact_builder.build(
            snap, active_plugins, raw_headlines=[n["title"] for n in sync_worker.news]
        )
        for sig in fact.plugin_signals:
            state["plugin_telemetry"][sig.module_id] = {
                "latency_ms": sig.latency_ms,
                "ok": sig.ok,
            }

        dossier = await council.evaluate(fact, equity_usd=req.equity_usd)
        state["symbol"] = sym
        state["latest_regime"] = fact.regime
        state["latest_dossier"] = dossier
        state["latest_confluence"] = {
            "score": fact.confluence_score,
            "aligned_plugins": fact.aligned_plugins,
            "total_plugins": fact.total_plugins,
            "mtf_alignment": fact.mtf_alignment,
            "passed": fact.confluence_passed,
            "reasons": fact.confluence_reasons,
        }

        if dossier.verdict == "A+ BUY ZONE" and integrations.settings.telegram_bot_token:
            tg = TelegramSync(
                integrations.settings.telegram_bot_token,
                integrations.settings.telegram_chat_id,
            )
            await tg.send_alert(
                f"<b>A+ BUY ZONE</b> {sym} @ {dossier.entry_price} | "
                f"Confluence {fact.confluence_score}/100 | R:R {dossier.rr_ratio}"
            )
        return {
            "dossier": dossier.model_dump(mode="json"),
            "regime": fact.regime,
            "confluence": state["latest_confluence"],
        }

    @app.post("/api/decision/approve")
    async def approve_decision(
        _req: DecisionRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        dossier: TradeDossier = state["latest_dossier"]
        if dossier.risk_verdict and not dossier.risk_verdict.approved:
            raise HTTPException(status_code=400, detail="Cannot approve trade vetoed by RiskEngine")
        rec_id = kb.record_decision(dossier, state["latest_regime"], status="APPROVED_DEMO")
        return {"ok": True, "record_id": rec_id, "status": "APPROVED_DEMO"}

    @app.post("/api/decision/reject")
    async def reject_decision(
        _req: DecisionRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        dossier: TradeDossier = state["latest_dossier"]
        rec_id = kb.record_decision(dossier, state["latest_regime"], status="REJECTED_SHADOW")
        return {"ok": True, "record_id": rec_id, "status": "REJECTED_SHADOW"}

    @app.post("/api/journal/evaluate")
    async def evaluate_journal(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        prices = {
            sym: bars[-1].close for sym, bars in sync_worker.bars_by_symbol.items() if bars
        }
        updated = kb.evaluate_pending_outcomes(prices)
        return {"ok": True, "updated": updated}

    @app.post("/api/kill-switch")
    async def kill_switch(
        req: KillSwitchRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        if req.action in ("SOFT", "HARD"):
            risk_engine.trigger_kill_switch(req.action)
        else:
            if not risk_engine.resume_kill_switch(req.confirmation):
                raise HTTPException(
                    status_code=400, detail="Type exact RESUME to clear kill-switch"
                )
        return {"kill_switch": risk_engine.kill_switch_state}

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

    @app.get("/api/settings/integrations")
    async def get_integrations(_user: str = Depends(require_auth)) -> dict[str, Any]:
        return integrations.get_masked()

    @app.post("/api/settings/integrations")
    async def save_integrations(
        req: IntegrationsConfigRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        cur = integrations.settings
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
        tg_tok = (
            req.telegram_bot_token
            if req.telegram_bot_token and "••••" not in req.telegram_bot_token
            else cur.telegram_bot_token
        )
        return integrations.save_and_reload(
            IntegrationSettings(
                exchange_provider=req.exchange_provider,
                bybit_api_key=b_key,
                bybit_api_secret=b_sec,
                telegram_bot_token=tg_tok,
                telegram_chat_id=req.telegram_chat_id or cur.telegram_chat_id,
            )
        )

    @app.post("/api/settings/exchange/test")
    async def test_exchange(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        s = integrations.settings
        if s.exchange_provider == "binance_spot":
            return await BinanceSpotDemoExchange(api_key=s.bybit_api_key).test_connection()
        return await BybitDemoExchange(s.bybit_api_key, s.bybit_api_secret).test_connection()

    @app.post("/api/settings/telegram/test")
    async def test_telegram(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        s = integrations.settings
        return await TelegramSync(s.telegram_bot_token, s.telegram_chat_id).send_alert(
            "ApexQuantLab v3.1 Test Alert (Demo Only)"
        )

    @app.post("/api/backtest")
    async def run_backtest_endpoint(
        req: BacktestRequest,
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        sym = req.symbol if req.symbol in SUPPORTED_PAIRS else state["symbol"]
        return await run_backtest(sym, sync_worker.bars_by_symbol[sym], equity_usd=req.equity_usd)

    @app.get("/api/quantstats")
    async def quantstats_summary(_user: str = Depends(require_auth)) -> dict[str, Any]:
        rows = kb.list_journal(100)
        rets = [float(r["outcome_24h_pct"]) for r in rows if r["outcome_24h_pct"] is not None]
        return compute_performance_report(rets)

    return app


app = create_app()
