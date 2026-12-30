from __future__ import annotations

from pathlib import Path

from fastapi.testclient import TestClient

from dashboard.api.app import create_app


def _auth_client(monkeypatch, tmp_path: Path, env: dict[str, str]):
    for k, v in env.items():
        if v is None:
            monkeypatch.delenv(k, raising=False)
        else:
            monkeypatch.setenv(k, v)
    app = create_app(db_path=tmp_path / "phase5.db")
    client = TestClient(app)
    pwd = env.get("DASHBOARD_PASSWORD") or "apex-demo-2026"
    r = client.get("/api/health", auth=("admin", pwd))
    assert r.status_code == 200
    return client, ("admin", pwd), {"X-Requested-With": "quant-ui"}


def test_live_execute_returns_403_on_cloud_run_sandbox(monkeypatch, tmp_path: Path) -> None:
    client, auth, headers = _auth_client(
        monkeypatch,
        tmp_path,
        {
            "K_SERVICE": "apex-quant-lab",
            "DASHBOARD_PASSWORD": "StrongPassword#2026!",
            "EXECUTION_MODE": "LIVE_SPOT",
            "ALLOW_LIVE_EXECUTION": "1",
            "LIVE_TRADE_PIN": "998877",
        },
    )
    r = client.post(
        "/api/live/execute",
        json={"symbol": "BTC/USDT", "quote_usdt": 25.0, "pin": "998877"},
        auth=auth,
        headers=headers,
    )
    assert r.status_code == 403
    assert "LIVE_LOCKED_SANDBOX" in r.json()["detail"]
    assert "CLOUD_RUN_SANDBOX" in r.json()["detail"]


def test_live_execute_returns_403_on_weak_password_or_missing_allow_flag(
    monkeypatch, tmp_path: Path
) -> None:
    client, auth, headers = _auth_client(
        monkeypatch,
        tmp_path,
        {
            "K_SERVICE": "",
            "K_REVISION": "",
            "DASHBOARD_PASSWORD": "apex-demo-2026",
            "EXECUTION_MODE": "LIVE_SPOT",
            "ALLOW_LIVE_EXECUTION": "0",
            "LIVE_TRADE_PIN": "998877",
        },
    )
    r = client.post(
        "/api/live/execute",
        json={"symbol": "BTC/USDT", "quote_usdt": 25.0, "pin": "998877"},
        auth=auth,
        headers=headers,
    )
    assert r.status_code == 403
    detail = r.json()["detail"]
    assert "LIVE_LOCKED_SANDBOX" in detail
    assert "WEAK_OR_DEFAULT_PASSWORD" in detail
    assert "ALLOW_LIVE_EXECUTION_NOT_ENABLED" in detail


def test_study_diagnostics_and_90d_edge_test_and_ui_elements(
    monkeypatch, tmp_path: Path
) -> None:
    client, auth, headers = _auth_client(
        monkeypatch,
        tmp_path,
        {
            "K_SERVICE": "apex-quant-lab",
            "DASHBOARD_PASSWORD": "apex-demo-2026",
            "EXECUTION_MODE": "PAPER",
        },
    )
    # Trigger brief so veto tracker executes
    r_brief = client.get("/api/pro-brief?refresh=true", auth=auth)
    assert r_brief.status_code == 200

    r_diag = client.get("/api/study/diagnostics", auth=auth)
    assert r_diag.status_code == 200
    d = r_diag.json()
    assert d["min_closed_trades"] == 25
    assert d["min_study_days"] == 14
    assert d["live_locked"] is True
    assert "CLOUD_RUN_SANDBOX" in d["live_lock_reasons"]
    assert len(d["launch_checklist"]) == 5
    for k in (
        "Macro Risk-Off",
        "Low R:R",
        "High Spread/Fee",
        "Session Chop",
        "BTC Bear Cash Mode",
    ):
        assert k in d["veto_breakdown_7d"]

    r_edge = client.post(
        "/api/study/edge-test-90d",
        json={"symbol": "BTC/USDT"},
        auth=auth,
        headers=headers,
    )
    assert r_edge.status_code == 200
    e = r_edge.json()
    assert e["symbol"] == "BTC/USDT"
    assert "0.25%" in e["fee_model"]
    assert "edge_proven" in e
    if not e["edge_proven"]:
        assert e["warning"] == "EDGE NOT PROVEN — FIX FILTERS BEFORE LIVE"

    html = Path("dashboard/ui/index.html").read_text(encoding="utf-8")
    js = Path("dashboard/ui/pro_desk_v9.js").read_text(encoding="utf-8")
    for token in (
        'id="study-diagnostic-panel"',
        'id="btn-run-90d-edge"',
        'id="veto-breakdown-body"',
        'id="launch-checklist-body"',
        'id="live-lock-badge"',
    ):
        assert token in html
    assert "refreshStudyDiagnostics" in js
    assert "run90dEdgeTest" in js
