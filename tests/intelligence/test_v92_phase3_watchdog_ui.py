from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dashboard.api.app import create_app


def test_v92_phase3_freshness_btc_bias_and_simple_english_ui(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DASHBOARD_PASSWORD", "apex-v92-strong-pass")
    monkeypatch.setenv("EXECUTION_MODE", "PAPER")

    app = create_app(
        db_path=tmp_path / "v92_p3.db",
        llm_cfg_path=tmp_path / "llm.json",
        integrations_cfg_path=tmp_path / "int.json",
        enable_background_sync=False,
    )
    auth = ("admin", "apex-v92-strong-pass")

    with TestClient(app) as client:
        rh = client.get("/api/health")
        assert rh.status_code == 200
        h = rh.json()
        assert "price_age_sec" in h
        assert "brief_age_sec" in h
        assert h["data_stale"] is False
        assert h["testnet_plumbing_banner"] is None

        rb = client.get("/api/pro-brief", auth=auth)
        assert rb.status_code == 200
        b = rb.json()
        assert b["btc_macro_bias"] in ("BULLISH", "BEARISH", "NEUTRAL")
        assert b["starter_core_4"] == ["BTC/USDT", "ETH/USDT", "SOL/USDT", "BNB/USDT"]

        html = client.get("/", auth=auth).text
        assert "Safety Lock: Ready" in html
        assert "stale-data-banner" in html
        assert "testnet-plumbing-banner" in html
        assert "tog-core4-whitelist" in html
        assert "Reset $50" in html
        assert "100dvh" in html
        assert "safe-area-inset-bottom" in html
        assert "<span>Study</span>" in html

        js = client.get("/pro_desk_v9.js").text
        assert "BTC_BEAR_CASH_MODE" in js
        assert "Auto-Buy at Entry Price" in js
        assert "Market Downtrend — Staying in Cash (Spot Protection)" in js
