from __future__ import annotations

import asyncio
import json
import os
import secrets
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import HTMLResponse, StreamingResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from pydantic import BaseModel

from connectors.llm.universal_llm import LLMSettings, UniversalLLMClient
from core.registry import ModuleRegistry
from core.risk_engine import RiskEngine
from core.schemas import MarketSnapshot, OHLCVBar, TradeDossier
from intelligence.ai_council import AICouncil
from intelligence.fact_builder import FactBuilder
from intelligence.knowledge_base import KnowledgeBase
from plugins.derivatives_radar.adapter import DerivativesRadarPlugin
from plugins.macro_regime.adapter import MacroRegimePlugin
from plugins.market_structure.adapter import MarketStructurePlugin
from plugins.quantstats_report.adapter import compute_performance_report
from plugins.ta_indicators.adapter import TAIndicatorsPlugin

security = HTTPBasic(auto_error=False)
_FAILED_ATTEMPTS: dict[str, list[float]] = defaultdict(list)


def _demo_bars(n: int = 60, start_price: float = 94500.0) -> list[OHLCVBar]:
    now_ms = int(time.time() * 1000)
    bars: list[OHLCVBar] = []
    p = start_price
    for i in range(n):
        ts = now_ms - (n - i) * 3600_000
        delta = ((i % 5) - 2) * 85.0 + 40.0
        o = p
        c = max(1000.0, p + delta)
        h = max(o, c) + 120.0
        lo = min(o, c) - 110.0
        bars.append(OHLCVBar(timestamp=ts, open=o, high=h, low=lo, close=c, volume=150.0 + i * 3))
        p = c
    return bars


class AnalyzeRequest(BaseModel):
    symbol: str = "BTC/USDT"
    equity_usd: float = 10000.0


class KillSwitchRequest(BaseModel):
    action: Literal["SOFT", "HARD", "RESUME"]
    confirmation: str = ""


class DecisionRequest(BaseModel):
    dossier_id: str | None = None


class LLMConfigRequest(BaseModel):
    provider: str = "openrouter"
    base_url: str = "https://openrouter.ai/api/v1"
    api_key: str = ""
    tier1_model: str = "openai/gpt-4o-mini"
    bull_model: str = "openai/gpt-4o-mini"
    bear_model: str = "deepseek/deepseek-chat"
    judge_model: str = "openai/gpt-4o-mini"


def create_app(
    db_path: str | Path | None = None,
    llm_cfg_path: str | Path = "shared_state/llm_config_enc.json",
) -> FastAPI:
    app = FastAPI(title="Agent-Native Modular Quant OS v2.5", version="2.5.0")
    resolved_db = db_path or os.environ.get("QUANT_DB_PATH", "shared_state/quant.db")

    risk_engine = RiskEngine()
    registry = ModuleRegistry()
    kb = KnowledgeBase(db_path=resolved_db)
    llm_client = UniversalLLMClient(config_path=llm_cfg_path)
    fact_builder = FactBuilder(knowledge_base=kb)
    council = AICouncil(llm_client=llm_client, risk_engine=risk_engine)

    bars = _demo_bars()
    state: dict[str, Any] = {
        "symbol": "BTC/USDT",
        "bars": bars,
        "latest_dossier": TradeDossier(symbol="BTC/USDT", entry_price=bars[-1].close),
        "latest_regime": "RANGE",
        "news": [
            {
                "source": "coindesk",
                "title": "Bitcoin holds key support near range mid",
                "tag": "NEUTRAL",
            },
            {"source": "decrypt", "title": "Spot ETF net inflows steady this week", "tag": "BULL"},
        ],
    }

    def _session_token() -> str:
        pwd = os.environ.get("DASHBOARD_PASSWORD", "")
        return secrets.token_hex(0) if not pwd else __import__("hashlib").sha256(
            f"quant-session:{pwd}".encode("utf-8")
        ).hexdigest()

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
        return {"ok": True, "version": "2.5.0", "mode": "demo_only"}

    @app.get("/", response_class=HTMLResponse)
    async def index(_user: str = Depends(require_auth)) -> HTMLResponse:
        ui_path = Path("dashboard/ui/index.html")
        resp = HTMLResponse(ui_path.read_text(encoding="utf-8"))
        resp.set_cookie(
            "quant_session",
            _session_token(),
            httponly=True,
            samesite="lax",
        )
        return resp

    @app.get("/api/state")
    async def get_state(_user: str = Depends(require_auth)) -> dict[str, Any]:
        dossier: TradeDossier = state["latest_dossier"]
        return {
            "symbol": state["symbol"],
            "kill_switch": risk_engine.kill_switch_state,
            "ai_status": llm_client.status,
            "candles": [b.model_dump() for b in state["bars"]],
            "dossier": dossier.model_dump(mode="json"),
            "plugins": [
                {
                    "module_id": p.module_id,
                    "enabled": p.enabled,
                    "weight": p.weight,
                    "why_it_exists": p.manifest.get("why_it_exists", ""),
                }
                for p in registry.list_plugins()
            ],
            "news": state["news"],
            "journal": kb.list_journal(30),
        }

    @app.get("/api/stream")
    async def stream(_user: str = Depends(require_auth)) -> StreamingResponse:
        async def event_gen():
            for _ in range(3):
                payload = json.dumps(
                    {
                        "symbol": state["symbol"],
                        "price": state["bars"][-1].close,
                        "verdict": state["latest_dossier"].verdict,
                        "kill_switch": risk_engine.kill_switch_state,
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
        bars_now = state["bars"]
        last = bars_now[-1].close
        snap = MarketSnapshot(
            symbol=req.symbol,
            price=last,
            bid=last - 5.0,
            ask=last + 5.0,
            spread_pct=0.0001,
            funding_rate=0.0001,
            ohlcv=bars_now,
        )
        enabled_map = {p.module_id: p for p in registry.list_plugins() if p.enabled}
        all_plugins = [
            (TAIndicatorsPlugin(), 3.0),
            (MarketStructurePlugin(), 3.0),
            (DerivativesRadarPlugin(), 3.0),
            (MacroRegimePlugin(), 3.0),
        ]
        active_plugins = [(p, t) for p, t in all_plugins if p.module_id in enabled_map]
        fact = await fact_builder.build(
            snap, active_plugins, raw_headlines=[n["title"] for n in state["news"]]
        )
        dossier = await council.evaluate(fact, equity_usd=req.equity_usd)
        state["symbol"] = req.symbol
        state["latest_regime"] = fact.regime
        state["latest_dossier"] = dossier
        return {"dossier": dossier.model_dump(mode="json"), "regime": fact.regime}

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
        saved = llm_client.save_and_reload(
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
        return saved

    @app.post("/api/settings/llm/test")
    async def test_llm_settings(
        _user: str = Depends(require_auth),
        _csrf: None = Depends(require_csrf),
    ) -> dict[str, Any]:
        return await llm_client.test_connection()

    @app.get("/api/quantstats")
    async def quantstats_summary(_user: str = Depends(require_auth)) -> dict[str, Any]:
        rows = kb.list_journal(100)
        rets = [float(r["outcome_24h_pct"]) for r in rows if r["outcome_24h_pct"] is not None]
        return compute_performance_report(rets)

    return app


app = create_app()
