from fastapi.testclient import TestClient

from dashboard.api.app import _FAILED_ATTEMPTS, create_app


def test_dashboard_auth_csrf_analyze_plugins_killswitch_and_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_PASSWORD", "strong-test-pass-123")
    from cryptography.fernet import Fernet

    monkeypatch.setenv("SETTINGS_MASTER_KEY", Fernet.generate_key().decode())
    _FAILED_ATTEMPTS.clear()

    app = create_app(
        db_path=tmp_path / "quant.db",
        llm_cfg_path=tmp_path / "llm_enc.json",
    )
    client = TestClient(app)

    # Health check is open
    assert client.get("/api/health").status_code == 200

    # Unauthenticated request rejected
    assert client.get("/api/state").status_code == 401

    auth = ("admin", "strong-test-pass-123")
    st = client.get("/api/state", auth=auth)
    assert st.status_code == 200
    assert st.json()["symbol"] == "BTC/USDT"

    # Missing CSRF header -> 403
    assert client.post("/api/analyze", auth=auth, json={"symbol": "BTC/USDT"}).status_code == 403

    # With CSRF header -> 200
    hdrs = {"X-Requested-With": "quant-ui"}
    an = client.post("/api/analyze", auth=auth, headers=hdrs, json={"symbol": "BTC/USDT"})
    assert an.status_code == 200
    assert an.json()["dossier"]["verdict"] == "WAIT — NO CLEAR EDGE"

    # Kill-switch SOFT + typed RESUME
    ks = client.post("/api/kill-switch", auth=auth, headers=hdrs, json={"action": "SOFT"})
    assert ks.json()["kill_switch"] == "SOFT"
    res_bad = client.post(
        "/api/kill-switch",
        auth=auth,
        headers=hdrs,
        json={"action": "RESUME", "confirmation": "wrong"},
    )
    assert res_bad.status_code == 400
    res_ok = client.post(
        "/api/kill-switch",
        auth=auth,
        headers=hdrs,
        json={"action": "RESUME", "confirmation": "RESUME"},
    )
    assert res_ok.json()["kill_switch"] == "ACTIVE"

    # Save encrypted LLM settings -> masked on GET
    saved = client.post(
        "/api/settings/llm",
        auth=auth,
        headers=hdrs,
        json={"provider": "openrouter", "api_key": "sk-or-test-9876"},
    )
    assert saved.status_code == 200
    assert saved.json()["api_key"] == "sk-••••9876"
