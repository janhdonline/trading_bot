import httpx
import pytest

from connectors.social.telegram_sync import TelegramSync


@pytest.mark.asyncio
async def test_telegram_copilot_commands_callbacks_and_auth():
    sent: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request.read().decode("utf-8"))
        return httpx.Response(200, json={"ok": True})

    tg = TelegramSync(
        bot_token="123:test",
        chat_id="999",
        transport=httpx.MockTransport(handler),
    )

    # Interactive Co-Pilot dossier alert
    res = await tg.send_copilot_dossier(
        dossier_id="d-1",
        symbol="BTC/USDT",
        verdict="A+ BUY ZONE",
        entry=95000.0,
        stop_loss=93000.0,
        tp1=100000.0,
        rr_ratio=2.5,
        confluence_score=88.5,
    )
    assert res["ok"] is True
    assert "inline_keyboard" in sent[-1]

    # Unauthorized sender rejected
    bad = await tg.handle_update(
        {"message": {"chat": {"id": "777"}, "text": "/status"}},
        get_status_fn=lambda: "OK",
        get_scan_fn=lambda: "SCAN",
        get_positions_fn=lambda: "POS",
        trigger_kill_fn=lambda: "KILLED",
        on_decision_fn=lambda a, d: f"{a}:{d}",
    )
    assert bad["ok"] is False

    # Authorized /kill command
    ok_kill = await tg.handle_update(
        {"message": {"chat": {"id": "999"}, "text": "/kill"}},
        get_status_fn=lambda: "OK",
        get_scan_fn=lambda: "SCAN",
        get_positions_fn=lambda: "POS",
        trigger_kill_fn=lambda: "SOFT_KILL_ACTIVATED",
        on_decision_fn=lambda a, d: f"{a}:{d}",
    )
    assert ok_kill["ok"] is True
    assert ok_kill["reply"] == "SOFT_KILL_ACTIVATED"

    # Authorized callback approve button
    ok_cb = await tg.handle_update(
        {
            "callback_query": {
                "message": {"chat": {"id": "999"}},
                "data": "approve:d-1",
            }
        },
        get_status_fn=lambda: "OK",
        get_scan_fn=lambda: "SCAN",
        get_positions_fn=lambda: "POS",
        trigger_kill_fn=lambda: "KILLED",
        on_decision_fn=lambda a, d: f"{a}:{d}",
    )
    assert ok_cb["ok"] is True
    assert ok_cb["reply"] == "approve:d-1"
