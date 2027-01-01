from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from dashboard.api.app import _FAILED_ATTEMPTS, create_app


def _make_client(monkeypatch, tmp_path: Path, env: dict[str, str]):
    for k, v in env.items():
        monkeypatch.setenv(k, v)
    _FAILED_ATTEMPTS.clear()
    app = create_app(
        db_path=tmp_path / "v921.db",
        llm_cfg_path=tmp_path / "llm_enc.json",
        integrations_cfg_path=tmp_path / "int_enc.json",
    )
    client = TestClient(app)
    pwd = env.get("DASHBOARD_PASSWORD", "apex-demo-2026")
    return client, ("admin", pwd), {"X-Requested-With": "quant-ui"}


def test_sandbox_blocks_live_binance_key_write_with_403(monkeypatch, tmp_path: Path) -> None:
    client, auth, hdrs = _make_client(
        monkeypatch,
        tmp_path,
        {
            "K_SERVICE": "apex-quant-lab",
            "DASHBOARD_PASSWORD": "apex-demo-2026",
            "EXECUTION_MODE": "PAPER",
        },
    )
    r = client.post(
        "/api/settings/integrations",
        auth=auth,
        headers=hdrs,
        json={
            "exchange_provider": "binance_spot_testnet",
            "binance_api_key": "REAL_BINANCE_KEY_123456",
            "binance_api_secret": "REAL_BINANCE_SECRET_999",
        },
    )
    assert r.status_code == 403
    assert "LIVE_KEYS_LOCKED_SANDBOX" in r.json()["detail"]


def test_telegram_chat_id_masked_on_get_and_preserved_and_cleared(
    monkeypatch, tmp_path: Path
) -> None:
    client, auth, hdrs = _make_client(
        monkeypatch,
        tmp_path,
        {
            "K_SERVICE": "apex-quant-lab",
            "DASHBOARD_PASSWORD": "apex-demo-2026",
            "EXECUTION_MODE": "PAPER",
        },
    )
    # Save Telegram + Binance Spot Testnet provider
    r1 = client.post(
        "/api/settings/integrations",
        auth=auth,
        headers=hdrs,
        json={
            "exchange_provider": "binance_spot_testnet",
            "bybit_api_key": "testnet-key-5566",
            "bybit_api_secret": "testnet-sec-7788",
            "telegram_bot_token": "998877:TG_TOKEN_ABCD",
            "telegram_chat_id": "7034124369",
        },
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["exchange_provider"] == "binance_spot_testnet"
    assert d1["telegram_chat_id"] == "****4369"
    assert "7034124369" not in str(d1)
    assert d1["has_telegram"] is True
    assert d1["live_locked"] is True

    # Re-saving with masked chat_id placeholder must NOT overwrite real chat_id
    r2 = client.post(
        "/api/settings/integrations",
        auth=auth,
        headers=hdrs,
        json={
            "exchange_provider": "binance_spot_testnet",
            "telegram_chat_id": "****4369",
        },
    )
    assert r2.status_code == 200
    assert r2.json()["telegram_chat_id"] == "****4369"
    assert r2.json()["has_telegram"] is True

    # Clear Telegram via Clear / Disconnect endpoint
    r3 = client.post(
        "/api/settings/integrations/clear",
        auth=auth,
        headers=hdrs,
        json={"target": "telegram"},
    )
    assert r3.status_code == 200
    d3 = r3.json()
    assert d3["has_telegram"] is False
    assert d3["telegram_bot_token"] == ""
    assert d3["telegram_chat_id"] == ""
    assert d3["has_bybit_keys"] is True  # Demo exchange untouched

    # Clear Demo Exchange
    r4 = client.post(
        "/api/settings/integrations/clear",
        auth=auth,
        headers=hdrs,
        json={"target": "demo_exchange"},
    )
    assert r4.status_code == 200
    assert r4.json()["has_bybit_keys"] is False


def test_llm_reset_safety_cap_and_v921_ui_copy(monkeypatch, tmp_path: Path) -> None:
    client, auth, hdrs = _make_client(
        monkeypatch,
        tmp_path,
        {
            "K_SERVICE": "apex-quant-lab",
            "DASHBOARD_PASSWORD": "apex-demo-2026",
            "EXECUTION_MODE": "PAPER",
        },
    )
    r_reset = client.post("/api/settings/llm/reset", auth=auth, headers=hdrs)
    assert r_reset.status_code == 200
    d_llm = r_reset.json()
    assert d_llm["provider"] == "google_gemini"
    assert d_llm["base_url"] == "https://generativelanguage.googleapis.com/v1beta/openai"
    assert d_llm["tier1_model"] == "gemini-2.5-flash"
    assert d_llm["api_key"] == ""

    r_cap = client.post(
        "/api/settings/safety",
        auth=auth,
        headers=hdrs,
        json={"max_live_trade_usd": 75.0},
    )
    assert r_cap.status_code == 200
    assert r_cap.json()["max_live_trade_usd"] == 75.0

    html = Path("dashboard/ui/index.html").read_text(encoding="utf-8")
    for must_have in (
        "V9.2 FINAL",
        "Safety Lock: Ready",
        "AI: Quant Local ($0)",
        "Data: Live",
        "Binance Spot Testnet (Recommended)",
        "Test Exchange Sync",
        "Reset to Zero-API Default",
        "Feed Fallback: Bybit",
        "Public Sandbox — Live Binance Spot API keys are locked here.",
    ):
        assert must_have in html

    for must_not_have in (
        "Google AI Pro $10/mo credits",
        "Cloud-Persistent Fernet",
        "Hot-Reload Poller",
        "Masked on GET",
        "enable_demo_trading",
    ):
        assert must_not_have not in html
