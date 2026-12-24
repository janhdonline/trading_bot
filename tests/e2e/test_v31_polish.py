from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from core.risk_engine import RiskEngine
from dashboard.api.app import _FAILED_ATTEMPTS, create_app
from dashboard.api.sync_worker import classify_headline


def test_kill_switch_persists_across_restarts(tmp_path):
    db_path = tmp_path / "quant.db"
    engine1 = RiskEngine(db_path=db_path)
    assert engine1.kill_switch_state == "ACTIVE"
    engine1.trigger_kill_switch("HARD")

    # Simulate process restart with a fresh RiskEngine reading same SQLite WAL db
    engine2 = RiskEngine(db_path=db_path)
    assert engine2.kill_switch_state == "HARD"
    assert engine2.resume_kill_switch("RESUME") is True

    engine3 = RiskEngine(db_path=db_path)
    assert engine3.kill_switch_state == "ACTIVE"


def test_headline_sentiment_classifier():
    assert classify_headline("Bitcoin ETF inflow hits weekly peak") == "BULL"
    assert classify_headline("Exchange hack triggers sharp drop") == "BEAR"
    assert classify_headline("Unconfirmed rumor of major listing") == "RUMOR"
    assert classify_headline("Markets trade sideways ahead of open") == "NEUTRAL"


def test_v31_dashboard_weights_models_macro_and_journal_eval(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_PASSWORD", "v31-test-pass")
    monkeypatch.setenv("SETTINGS_MASTER_KEY", Fernet.generate_key().decode())
    _FAILED_ATTEMPTS.clear()

    app = create_app(
        db_path=tmp_path / "quant.db",
        llm_cfg_path=tmp_path / "llm_enc.json",
        integrations_cfg_path=tmp_path / "int_enc.json",
        enable_background_sync=False,
    )
    client = TestClient(app)
    auth = ("admin", "v31-test-pass")
    hdrs = {"X-Requested-With": "quant-ui"}

    # Full v3.1 state payload check
    st = client.get("/api/state", auth=auth)
    assert st.status_code == 200
    body = st.json()
    assert "macro_events" in body
    assert "feed_status" in body
    assert "llm_settings" in body

    # Analyze with custom equity populates plugin latency_ms
    an = client.post(
        "/api/analyze",
        auth=auth,
        headers=hdrs,
        json={"symbol": "BTC/USDT", "equity_usd": 25000.0},
    )
    assert an.status_code == 200
    st2 = client.get("/api/state", auth=auth).json()
    assert st2["equity_usd"] == 25000.0
    ta_entry = next(p for p in st2["plugins"] if p["module_id"] == "ta_indicators")
    assert ta_entry["latency_ms"] is not None

    # Update plugin weight and restore it cleanly
    orig_weight = ta_entry["weight"]
    w_resp = client.post(
        "/api/plugins/ta_indicators/weight",
        auth=auth,
        headers=hdrs,
        json={"weight": 0.35},
    )
    assert w_resp.status_code == 200
    assert w_resp.json()["weight"] == 0.35
    client.post(
        "/api/plugins/ta_indicators/weight",
        auth=auth,
        headers=hdrs,
        json={"weight": orig_weight},
    )

    # Fetch models endpoint (graceful empty list when no key)
    fm = client.post("/api/settings/llm/models", auth=auth, headers=hdrs)
    assert fm.status_code == 200
    assert fm.json()["count"] == 0

    # Manual shadow outcome evaluation endpoint
    ev = client.post("/api/journal/evaluate", auth=auth, headers=hdrs)
    assert ev.status_code == 200
    assert ev.json()["ok"] is True
