from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from dashboard.api.app import _FAILED_ATTEMPTS, create_app


def test_v32_scanner_timeframes_overlays_and_positions_heat_cap(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_PASSWORD", "v32-test-pass")
    monkeypatch.setenv("SETTINGS_MASTER_KEY", Fernet.generate_key().decode())
    _FAILED_ATTEMPTS.clear()

    app = create_app(
        db_path=tmp_path / "quant.db",
        llm_cfg_path=tmp_path / "llm_enc.json",
        integrations_cfg_path=tmp_path / "int_enc.json",
        enable_background_sync=False,
    )
    client = TestClient(app)
    auth = ("admin", "v32-test-pass")
    hdrs = {"X-Requested-With": "quant-ui"}

    # 1. Scan all 5 pairs
    scan = client.post("/api/scan-all", auth=auth, headers=hdrs)
    assert scan.status_code == 200
    body = scan.json()
    assert body["scanned_count"] == 5
    scores = [item["confluence_score"] for item in body["scanner"]]
    assert scores == sorted(scores, reverse=True)

    # 2. Timeframe switching (4h / 1h / 15m) + indicators + L2 depth
    for tf in ("4h", "1h", "15m"):
        st = client.get(f"/api/state?symbol=SOL/USDT&timeframe={tf}", auth=auth)
        assert st.status_code == 200
        d = st.json()
        assert d["symbol"] == "SOL/USDT"
        assert d["timeframe"] == tf
        assert len(d["indicators"]["ema20"]) == len(d["candles"])
        assert len(d["orderbook_levels"]["bids"]) == 5

    # 3. Open two 1.0% risk demo positions -> 2.0% heat (allowed)
    p1 = client.post(
        "/api/positions/open",
        auth=auth,
        headers=hdrs,
        json={"symbol": "BTC/USDT", "equity_usd": 10000.0, "risk_pct": 0.01},
    )
    assert p1.status_code == 200
    assert p1.json()["portfolio_heat_pct"] == 0.01

    p2 = client.post(
        "/api/positions/open",
        auth=auth,
        headers=hdrs,
        json={"symbol": "SOL/USDT", "equity_usd": 10000.0, "risk_pct": 0.01},
    )
    assert p2.status_code == 200
    assert p2.json()["portfolio_heat_pct"] == 0.02

    # 4. Third 1.0% risk position -> 3.0% > 2.5% hard heat cap -> MUST be vetoed!
    p3 = client.post(
        "/api/positions/open",
        auth=auth,
        headers=hdrs,
        json={"symbol": "ETH/USDT", "equity_usd": 10000.0, "risk_pct": 0.01},
    )
    assert p3.status_code == 400
    assert "VETO_PORTFOLIO_HEAT" in p3.json()["detail"]

    # 5. Close first position -> heat drops back to 1.0%
    pos1_id = p1.json()["position"]["id"]
    closed = client.post(f"/api/positions/{pos1_id}/close", auth=auth, headers=hdrs)
    assert closed.status_code == 200
    assert closed.json()["portfolio_heat_pct"] == 0.01
