from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from dashboard.api.app import create_app


def test_v92_phase4_chart_zones_progress_bar_preview_and_estop_assets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("DASHBOARD_PASSWORD", "apex-v92-strong-pass")
    monkeypatch.setenv("EXECUTION_MODE", "PAPER")

    app = create_app(
        db_path=tmp_path / "v92_p4.db",
        llm_cfg_path=tmp_path / "llm.json",
        integrations_cfg_path=tmp_path / "int.json",
        enable_background_sync=False,
    )
    auth = ("admin", "apex-v92-strong-pass")

    with TestClient(app) as client:
        html = client.get("/", auth=auth).text
        assert "chart-zone-overlay" in html
        assert "zone-profit" in html
        assert "zone-risk" in html
        assert "ApexChartZones" in html
        assert "simple-positions-cards" in html
        assert "pretrade-preview-modal" in html
        assert "Micro-Order: Single TP/SL" in html
        assert "btn-simple-estop" in html
        assert "estop-confirm-modal" in html

        js = client.get("/pro_desk_v9.js").text
        assert "renderSimpleOpenPositions" in js
        assert "openPreTradePreview" in js
        assert "STOPPED (Confirmed)" in js
        assert "Failed — Retry" in js
