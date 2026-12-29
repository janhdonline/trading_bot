from __future__ import annotations

import base64
import json
from pathlib import Path

from fastapi.testclient import TestClient

from core.db import init_db
from core.firestore_sync import FirestoreSync
from core.risk_engine import RiskEngine
from dashboard.api.app import create_app
from intelligence.knowledge_base import KnowledgeBase
from intelligence.paper_broker import PaperBroker


def _auth_headers(user: str = "admin", pw: str = "testpass") -> dict[str, str]:
    tok = base64.b64encode(f"{user}:{pw}".encode()).decode()
    return {"Authorization": f"Basic {tok}", "X-Requested-With": "quant-ui"}


def test_price_alerts_crud_trigger_and_firestore_restore(tmp_path: Path) -> None:
    db_path = tmp_path / "alerts.db"
    init_db(db_path)
    kb = KnowledgeBase(db_path)

    a1 = kb.create_price_alert(
        symbol="BTC/USDT", condition="ABOVE", target_price=95000.0, note="Breakout trigger"
    )
    a2 = kb.create_price_alert(
        symbol="AVAX/USDT", condition="BELOW", target_price=22.5, note="Support sweep"
    )
    assert a1["status"] == "ACTIVE"
    assert len([a for a in kb.list_price_alerts() if a["status"] == "ACTIVE"]) == 2

    # Not triggered yet
    assert kb.evaluate_price_alerts({"BTC/USDT": 94000.0}) == []
    # Trigger BTC ABOVE
    fired = kb.evaluate_price_alerts({"BTC/USDT": 95125.0})
    assert len(fired) == 1
    assert fired[0]["id"] == a1["id"]
    assert fired[0]["status"] == "TRIGGERED"
    assert fired[0]["trigger_price_seen"] == 95125.0

    # Cancel AVAX alert
    assert kb.cancel_price_alert(a2["id"]) is True
    assert len([a for a in kb.list_price_alerts() if a["status"] == "ACTIVE"]) == 0

    # Verify FirestoreSync.restore_into_sqlite restores price_alerts
    db2 = tmp_path / "restored.db"
    init_db(db2)
    fs = FirestoreSync(project_id="demo-proj", database_id="demo-db")

    def _fake_list_docs(col_name: str, page_size: int = 200) -> list[dict]:
        if col_name == "price_alerts":
            return [a1]
        return []

    fs.list_docs = _fake_list_docs  # type: ignore[method-assign]
    counts = fs.restore_into_sqlite(db2)
    assert counts["price_alerts"] == 1
    restored = KnowledgeBase(db2).list_price_alerts()
    assert len(restored) == 1
    assert restored[0]["id"] == a1["id"]


def test_paper_broker_cloud_sync_and_breakeven_analytics(tmp_path: Path) -> None:
    db_path = tmp_path / "broker.db"
    init_db(db_path)
    kb = KnowledgeBase(db_path)
    sync_calls: list[str] = []
    kb.sync_position_to_cloud = lambda pid: sync_calls.append(pid)  # type: ignore[method-assign]

    pos = kb.open_demo_position(
        position_id="pos-eth-1",
        symbol="ETH/USDT",
        side="LONG",
        entry_price=3000.0,
        stop_loss=2940.0,
        take_profit_1=3060.0,
        take_profit_2=3180.0,
        qty=1000.0 / 3000.0,
        notional_usd=1000.0,
        risk_usd=20.0,
        risk_pct=0.002,
    )
    broker = PaperBroker(kb, RiskEngine(db_path=db_path))

    # 1. Hit TP1 -> partial exit + breakeven + cloud sync
    r1 = broker.process_price_ticks({"ETH/USDT": 3065.0}, {"ETH/USDT": 15.0})
    assert any(e["event"] == "TP1_PARTIAL_BREAKEVEN" for e in r1["events"])
    assert pos["id"] in sync_calls

    # 2. Trail ATR stop upward -> cloud sync
    sync_calls.clear()
    r2 = broker.process_price_ticks({"ETH/USDT": 3140.0}, {"ETH/USDT": 15.0})
    assert any(e["event"] == "ATR_TRAIL_UPDATE" for e in r2["events"])
    assert pos["id"] in sync_calls

    # 3. Hit TP2 -> full exit + cloud sync
    sync_calls.clear()
    r3 = broker.process_price_ticks({"ETH/USDT": 3190.0}, {"ETH/USDT": 15.0})
    assert any(e["event"] == "TP2_FULL_EXIT" for e in r3["events"])
    assert pos["id"] in sync_calls

    # Verify per-pair analytics reflects the closed winner
    analytics = kb.get_paper_analytics()
    assert analytics["closed_trades"] == 1
    assert analytics["win_rate_pct"] == 100.0
    assert analytics["net_pnl_usd"] > 0
    assert analytics["by_symbol"][0]["symbol"] == "ETH/USDT"

    # Test manual 1-tap SL -> BE on a fresh position
    pos2 = kb.open_demo_position(
        position_id="pos-sui-2",
        symbol="SUI/USDT",
        side="SHORT",
        entry_price=3.80,
        stop_loss=3.95,
        take_profit_1=3.65,
        take_profit_2=3.40,
        qty=500.0 / 3.80,
        notional_usd=500.0,
        risk_usd=15.0,
        risk_pct=0.0015,
    )
    updated = kb.move_position_sl_to_breakeven(pos2["id"])
    assert updated is not None
    assert updated["stop_loss"] == 3.80
    assert updated["risk_pct"] == 0.0
    assert updated["risk_usd"] == 0.0


def test_v73_pwa_alerts_breakeven_csv_and_10_pairs_api(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("DASHBOARD_USERNAME", "admin")
    monkeypatch.setenv("DASHBOARD_PASSWORD", "testpass")
    monkeypatch.setenv("QUANT_ENABLE_BG_SYNC", "0")
    monkeypatch.setenv("QUANT_DB_PATH", str(tmp_path / "api_v73.db"))
    app = create_app()
    hdrs = _auth_headers()

    with TestClient(app) as client:
        # Unauthenticated PWA assets + CSP worker-src
        r_man = client.get("/manifest.webmanifest")
        assert r_man.status_code == 200
        man = r_man.json()
        assert man["display"] == "standalone"
        assert "worker-src 'self'" in r_man.headers.get("content-security-policy", "")

        r_ico = client.get("/icon.svg")
        assert r_ico.status_code == 200
        assert "image/svg+xml" in r_ico.headers.get("content-type", "")

        r_sw = client.get("/sw.js")
        assert r_sw.status_code == 200
        assert "javascript" in r_sw.headers.get("content-type", "")

        # Health v7.3.0+
        r_h = client.get("/api/health")
        assert r_h.status_code == 200
        assert r_h.json()["version"] == "9.0.0"
        assert r_h.json()["pwa_enabled"] is True

        # 10-pair universe selection (AVAX/USDT and SUI/USDT)
        r_st = client.get("/api/state?symbol=AVAX/USDT&timeframe=1h", headers=hdrs)
        assert r_st.status_code == 200
        st = r_st.json()
        assert st["symbol"] == "AVAX/USDT"
        assert len(st["extended_pairs"]) == 5
        assert len(st["all_pairs"]) == 10
        assert "SUI/USDT" in st["extended_pairs"]
        assert "paper_analytics" in st
        assert "alerts" in st

        # Price Alerts API CRUD
        r_cr = client.post(
            "/api/alerts",
            headers=hdrs,
            json={
                "symbol": "SUI/USDT",
                "condition": "ABOVE",
                "target_price": 4.25,
                "note": "SUI break",
            },
        )
        assert r_cr.status_code == 200
        aid = r_cr.json()["alert"]["id"]
        assert len(client.get("/api/alerts", headers=hdrs).json()["alerts"]) == 1
        assert client.delete(f"/api/alerts/{aid}", headers=hdrs).status_code == 200

        # Open paper position -> 1-Tap SL -> BE -> Close -> CSV export
        r_open = client.post(
            "/api/positions/open",
            headers=hdrs,
            json={"symbol": "AVAX/USDT", "side": "LONG", "equity_usd": 10000.0, "risk_pct": 0.005},
        )
        assert r_open.status_code == 200
        pid = r_open.json()["position"]["id"]

        r_be = client.post(f"/api/positions/{pid}/breakeven", headers=hdrs)
        assert r_be.status_code == 200
        pos_be = r_be.json()["position"]
        assert pos_be["stop_loss"] == pos_be["entry_price"]
        assert pos_be["risk_pct"] == 0.0

        r_csv = client.get("/api/journal/export.csv", headers=hdrs)
        assert r_csv.status_code == 200
        assert "text/csv" in r_csv.headers.get("content-type", "")
        assert "symbol,verdict,status" in r_csv.text


def test_h1_2027_macro_calendar_populated() -> None:
    cal_path = Path(__file__).resolve().parents[2] / "config" / "events_calendar.json"
    data = json.loads(cal_path.read_text(encoding="utf-8"))
    events_2027 = [
        e for e in data.get("events", []) if str(e.get("timestamp_utc", "")).startswith("2027-")
    ]
    assert len(events_2027) >= 16
    assert all(e.get("impact") == "HIGH" for e in events_2027)
