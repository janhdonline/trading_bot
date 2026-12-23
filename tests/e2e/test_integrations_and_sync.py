from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from dashboard.api.app import _FAILED_ATTEMPTS, create_app


def test_integrations_encryption_multipair_and_backtest(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_PASSWORD", "v26-test-pass")
    monkeypatch.setenv("SETTINGS_MASTER_KEY", Fernet.generate_key().decode())
    _FAILED_ATTEMPTS.clear()

    int_file = tmp_path / "integrations_enc.json"
    app = create_app(
        db_path=tmp_path / "quant.db",
        llm_cfg_path=tmp_path / "llm_enc.json",
        integrations_cfg_path=int_file,
    )
    client = TestClient(app)
    auth = ("admin", "v26-test-pass")
    hdrs = {"X-Requested-With": "quant-ui"}

    # Switch pair to ETH/USDT
    st = client.get("/api/state?symbol=ETH/USDT", auth=auth)
    assert st.status_code == 200
    assert st.json()["symbol"] == "ETH/USDT"

    # Save encrypted Bybit + Telegram settings
    saved = client.post(
        "/api/settings/integrations",
        auth=auth,
        headers=hdrs,
        json={
            "bybit_api_key": "byb-demo-key-1234",
            "bybit_api_secret": "byb-demo-sec-5678",
            "telegram_bot_token": "123456:tg-token-9999",
            "telegram_chat_id": "987654321",
        },
    )
    assert saved.status_code == 200
    assert saved.json()["bybit_api_key"] == "byb••••1234"
    assert saved.json()["telegram_bot_token"] == "••••9999"
    assert "123456:tg-token-9999" not in int_file.read_text(encoding="utf-8")

    # Run backtest endpoint
    bt = client.post("/api/backtest", auth=auth, headers=hdrs, json={"symbol": "ETH/USDT"})
    assert bt.status_code == 200
    assert bt.json()["symbol"] == "ETH/USDT"
    assert "metrics" in bt.json()
