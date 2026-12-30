from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import parse_qs

import httpx
import pytest
from fastapi.testclient import TestClient

from connectors.social.telegram_sync import TelegramSync
from dashboard.api.app import create_app


def _mock_binance_handler(req: httpx.Request) -> httpx.Response:
    path = req.url.path
    params = parse_qs(req.url.query.decode("utf-8"))
    if path == "/api/v3/time":
        return httpx.Response(200, json={"serverTime": 1_700_000_000_000})
    if path == "/api/v3/exchangeInfo":
        return httpx.Response(
            200,
            json={
                "symbols": [
                    {
                        "symbol": "ETHUSDT",
                        "baseAsset": "ETH",
                        "quoteAsset": "USDT",
                        "filters": [
                            {"filterType": "PRICE_FILTER", "tickSize": "0.01"},
                            {
                                "filterType": "LOT_SIZE",
                                "stepSize": "0.0001",
                                "minQty": "0.0001",
                            },
                            {"filterType": "NOTIONAL", "minNotional": "10.0"},
                            {
                                "filterType": "PERCENT_PRICE_BY_SIDE",
                                "askMultiplierUp": "5.0",
                                "askMultiplierDown": "0.2",
                            },
                        ],
                    }
                ]
            },
        )
    if path == "/api/v3/ticker/price":
        return httpx.Response(200, json={"symbol": "ETHUSDT", "price": "2500.00"})
    if path == "/api/v3/account":
        return httpx.Response(
            200,
            json={
                "balances": [
                    {"asset": "USDT", "free": "500.00", "locked": "0.00"},
                    {"asset": "ETH", "free": "0.0999", "locked": "0.00"},
                ]
            },
        )
    if path == "/api/v3/order" and req.method == "POST":
        flat = {k: v[0] for k, v in params.items()}
        return httpx.Response(
            200,
            json={
                "symbol": "ETHUSDT",
                "orderId": 401,
                "clientOrderId": flat.get("newClientOrderId", ""),
                "status": "FILLED",
                "executedQty": "0.1000",
                "cummulativeQuoteQty": flat.get("quoteOrderQty", "250.00"),
            },
        )
    if path == "/api/v3/orderList/oco" and req.method == "POST":
        return httpx.Response(200, json={"orderListId": 901})
    return httpx.Response(404)


def test_v90_health_sw_and_pro_desk_js_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DASHBOARD_PASSWORD", "apex-v9-test")
    monkeypatch.setenv("EXECUTION_MODE", "PAPER")
    app = create_app(
        db_path=tmp_path / "v9_assets.db",
        llm_cfg_path=tmp_path / "llm.json",
        integrations_cfg_path=tmp_path / "int.json",
        enable_background_sync=False,
    )
    auth = ("admin", "apex-v9-test")
    with TestClient(app) as client:
        rh = client.get("/api/health")
        assert rh.status_code == 200
        h = rh.json()
        assert h["status"] == "ok"
        assert h["ok"] is True
        assert h["version"] == "9.0.0"
        assert h["execution_mode"] == "PAPER"
        assert h["region_ok"] is True
        assert isinstance(h["uptime_sec"], int)

        rsw = client.get("/sw.js")
        assert rsw.status_code == 200
        sw_txt = rsw.text
        assert "apex-quant-v9.0.0" in sw_txt
        assert "/api/live/" in sw_txt
        assert "/api/pro-brief" in sw_txt

        rjs = client.get("/pro_desk_v9.js")
        assert rjs.status_code == 200
        assert "javascript" in rjs.headers["content-type"]
        assert "/api/pro-brief" in rjs.text
        assert "focus-mode" in rjs.text

        rui = client.get("/", auth=auth)
        assert rui.status_code == 200
        html = rui.text
        assert "v9.0 PRO DESK" in html
        assert "/pro_desk_v9.js" in html
        assert "pro-desk-card" in html
        assert "live-pin-modal" in html
        assert "readiness-panel" in html


def test_v90_multi_agent_desk_endpoints(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DASHBOARD_PASSWORD", "apex-v9-test")
    monkeypatch.setenv("EXECUTION_MODE", "PAPER")
    app = create_app(
        db_path=tmp_path / "v9_desk.db",
        llm_cfg_path=tmp_path / "llm.json",
        integrations_cfg_path=tmp_path / "int.json",
        enable_background_sync=False,
    )
    auth = ("admin", "apex-v9-test")
    with TestClient(app) as client:
        rb = client.get("/api/pro-brief", auth=auth)
        assert rb.status_code == 200
        brief = rb.json()
        assert brief["execution_mode"] == "PAPER"
        assert brief["action"] in ("EXECUTE NOW", "ARM TRIGGER", "STAND DOWN")
        assert len(brief["brief_lines"]) == 4
        assert brief["timestamp_bst"].endswith("BST")
        assert len(brief["agent_heartbeats"]) == 5

        rtp = client.get("/api/top-pick", auth=auth)
        assert rtp.status_code == 200
        tp = rtp.json()
        assert len(tp["ranked_candidates"]) == 10
        assert tp["top_pick"]["symbol"] == brief["top_symbol"]

        rm = client.get("/api/macro-desk", auth=auth)
        assert rm.status_code == 200
        md = rm.json()
        assert "macro_stance" in md
        assert "session" in md

        rag = client.get("/api/agents/status", auth=auth)
        assert rag.status_code == 200
        assert len(rag.json()["agents"]) == 5

        rw = client.get("/api/audit/weekly", auth=auth)
        assert rw.status_code == 200
        assert rw.json()["status"] == "COLLECTING_DATA"
        assert rw.json()["timestamp_bst"].endswith("BST")

        rr = client.get("/api/readiness", auth=auth)
        assert rr.status_code == 200
        assert rr.json()["status"] == "COLLECTING_DATA"
        assert len(rr.json()["gates"]) == 5


def test_v90_live_execute_auth_csrf_pin_lockout_and_testnet_mock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DASHBOARD_PASSWORD", "apex-v9-test")
    monkeypatch.setenv("LIVE_TRADE_PIN", "8426")
    monkeypatch.setenv("EXECUTION_MODE", "BINANCE_TESTNET")
    monkeypatch.setenv("BINANCE_API_KEY", "test_bn_key_123456")
    monkeypatch.setenv("BINANCE_API_SECRET", "test_bn_secret_123456")

    app_lock = create_app(
        db_path=tmp_path / "v9_lock.db",
        llm_cfg_path=tmp_path / "llm1.json",
        integrations_cfg_path=tmp_path / "int1.json",
        enable_background_sync=False,
        live_transport=httpx.MockTransport(_mock_binance_handler),
    )
    auth = ("admin", "apex-v9-test")
    csrf = {"X-Requested-With": "quant-ui"}

    with TestClient(app_lock) as client:
        # 1. Unauthenticated -> 401
        r_unauth = client.post("/api/live/execute", json={"pin": "8426"}, headers=csrf)
        assert r_unauth.status_code == 401

        # 2. Missing CSRF -> 403
        r_nocsrf = client.post("/api/live/execute", json={"pin": "8426"}, auth=auth)
        assert r_nocsrf.status_code == 403

        # 3. 5 wrong PIN attempts -> 429 lockout
        for i in range(5):
            r_bad = client.post(
                "/api/live/execute",
                json={"pin": "0000", "symbol": "ETH/USDT", "quote_usdt": 100.0},
                auth=auth,
                headers=csrf,
            )
            if i < 4:
                assert r_bad.status_code == 403
            else:
                assert r_bad.status_code == 429

        # Even valid PIN rejected during 15m lockout
        r_still_locked = client.post(
            "/api/live/execute",
            json={"pin": "8426", "symbol": "ETH/USDT", "quote_usdt": 100.0},
            auth=auth,
            headers=csrf,
        )
        assert r_still_locked.status_code == 429

    # Fresh app instance with valid PIN -> executes Split-OCO on mocked Testnet
    app_exec = create_app(
        db_path=tmp_path / "v9_exec.db",
        llm_cfg_path=tmp_path / "llm2.json",
        integrations_cfg_path=tmp_path / "int2.json",
        enable_background_sync=False,
        live_transport=httpx.MockTransport(_mock_binance_handler),
    )
    with TestClient(app_exec) as client:
        r_ok = client.post(
            "/api/live/execute",
            json={
                "pin": "8426",
                "symbol": "ETH/USDT",
                "quote_usdt": 250.0,
                "stop_loss": 2450.0,
                "take_profit_1": 2550.0,
                "take_profit_2": 2625.0,
            },
            auth=auth,
            headers=csrf,
        )
        assert r_ok.status_code == 200
        body = r_ok.json()
        assert body["ok"] is True
        assert body["oco_mode"] == "SPLIT_2X_OCO"

        r_acc = client.get("/api/live/account", auth=auth)
        assert r_acc.status_code == 200
        acc = r_acc.json()
        assert acc["execution_mode"] == "BINANCE_TESTNET"
        assert acc["has_binance_keys"] is True
        assert "test_bn_secret_123456" not in r_acc.text
        assert len(acc["live_intents"]) == 1
        assert acc["live_intents"][0]["status"] == "OCO_ACTIVE"


@pytest.mark.asyncio
async def test_v90_telegram_strict_chat_id_lock_and_bst_commands() -> None:
    sent: list[str] = []

    def _tg_handler(req: httpx.Request) -> httpx.Response:
        sent.append(req.read().decode("utf-8"))
        return httpx.Response(200, json={"ok": True})

    base_cbs: dict[str, Any] = {
        "get_status_fn": lambda: "STATUS OK",
        "get_scan_fn": lambda: "SCAN OK",
        "get_positions_fn": lambda: "POS OK",
        "trigger_kill_fn": lambda: "KILL OK",
        "on_decision_fn": lambda a, d: f"{a}:{d}",
        "get_brief_fn": lambda: "<b>Desk Brief</b> | 2026-12-29 19:00 BST",
        "get_macro_fn": lambda: "<b>Macro Desk</b> | 2026-12-29 19:00 BST",
        "get_psych_fn": lambda: "<b>Discipline Guard</b> | 2026-12-29 19:00 BST",
        "get_agents_fn": lambda: "<b>5 Agents</b> | 2026-12-29 19:00 BST",
        "get_weekly_fn": lambda: "<b>7D Audit</b> | 2026-12-29 19:00 BST",
        "get_live_status_fn": lambda: "<b>Live Mode: PAPER</b> | 2026-12-29 19:00 BST",
    }

    # 1. Empty configured chat_id MUST drop commands (zero-loophole chat_id lock)
    tg_unconfigured = TelegramSync(
        bot_token="123:ABC", chat_id="", transport=httpx.MockTransport(_tg_handler)
    )
    dropped = await tg_unconfigured.handle_update(
        {"message": {"chat": {"id": "999"}, "text": "/brief"}}, **base_cbs
    )
    assert dropped["ok"] is False

    # 2. Mismatched chat_id dropped
    tg = TelegramSync(
        bot_token="123:ABC", chat_id="999", transport=httpx.MockTransport(_tg_handler)
    )
    bad = await tg.handle_update(
        {"message": {"chat": {"id": "111"}, "text": "/brief"}}, **base_cbs
    )
    assert bad["ok"] is False

    # 3. Authorized chat_id dispatches all 6 v9.0 commands with BST timestamps
    for cmd in ("/brief", "/macro", "/psych", "/agents", "/weekly", "/live_status"):
        res = await tg.handle_update(
            {"message": {"chat": {"id": "999"}, "text": cmd}}, **base_cbs
        )
        assert res["ok"] is True
        assert "BST" in res["reply"]


def test_v90_paper_mode_probes_live_binance_region_451(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DASHBOARD_PASSWORD", "apex-v9-test")
    monkeypatch.setenv("EXECUTION_MODE", "PAPER")
    seen_urls: list[str] = []

    def _blocked_451_handler(req: httpx.Request) -> httpx.Response:
        seen_urls.append(str(req.url))
        if req.url.path == "/api/v3/time":
            return httpx.Response(
                451, json={"code": 0, "msg": "Service unavailable from a restricted location."}
            )
        return httpx.Response(404)

    app = create_app(
        db_path=tmp_path / "v9_451.db",
        llm_cfg_path=tmp_path / "llm.json",
        integrations_cfg_path=tmp_path / "int.json",
        enable_background_sync=False,
        live_transport=httpx.MockTransport(_blocked_451_handler),
    )
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200
        h = r.json()
        assert h["execution_mode"] == "PAPER"
        assert h["region_ok"] is False
        assert h["region_status"] == "REGION_BLOCKED_451"
        assert any(u.startswith("https://api.binance.com/api/v3/time") for u in seen_urls)


@pytest.mark.asyncio
async def test_v90_ws_tick_never_mixes_with_unsynced_seed_and_fng_fallback(
    tmp_path: Path,
) -> None:
    from connectors.integrations_store import IntegrationsStore
    from connectors.macro.fundamental_sentiment_feed import FundamentalSentimentFeed
    from dashboard.api.sync_worker import LiveSyncWorker
    from intelligence.knowledge_base import KnowledgeBase

    kb = KnowledgeBase(db_path=tmp_path / "sync_guard.db")
    ints = IntegrationsStore(config_path=tmp_path / "int.json", state_store=kb)
    sw = LiveSyncWorker(integrations=ints, kb=kb)
    sw.live_sync_started = True
    seed_sui = sw.bars_by_symbol["SUI/USDT"][-1].close

    # Live WS tick must NOT overwrite un-synced synthetic seed bar
    sw.apply_live_price("SUI/USDT", 0.5443)
    assert sw.bars_by_symbol["SUI/USDT"][-1].close == seed_sui

    # Once marked synced, live tick applies normally
    sw.synced_live_symbols.add("SUI/USDT")
    sw.apply_live_price("SUI/USDT", 0.5443)
    assert sw.bars_by_symbol["SUI/USDT"][-1].close == pytest.approx(0.5443)

    # F&G fallback explicitly tagged (Cached/Fallback)
    feed = FundamentalSentimentFeed()
    res = await feed.fetch()
    assert res["fng_is_fallback"] is True
    assert "(Cached/Fallback)" in res["fear_greed_label"]


