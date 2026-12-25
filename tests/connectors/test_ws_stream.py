import json

import httpx
import pytest

from connectors.exchanges.ws_stream import BinancePublicWSStream, parse_mini_ticker
from connectors.social.telegram_sync import TelegramSync


def test_parse_mini_ticker_valid_and_invalid_payloads():
    valid = json.dumps({"stream": "btcusdt@miniTicker", "data": {"s": "BTCUSDT", "c": "64250.55"}})
    assert parse_mini_ticker(valid) == ("BTC/USDT", 64250.55)

    direct = json.dumps({"s": "SOLUSDT", "c": "142.30"})
    assert parse_mini_ticker(direct) == ("SOL/USDT", 142.3)

    assert parse_mini_ticker("not-json") is None
    assert parse_mini_ticker(json.dumps({"s": "DOGEUSDT", "c": "0.15"})) == ("DOGE/USDT", 0.15)
    assert parse_mini_ticker(json.dumps({"s": "SHIBUSDT", "c": "0.00002"})) is None
    assert parse_mini_ticker(json.dumps({"s": "BTCUSDT", "c": "-1"})) is None


def test_ws_stream_url_combines_supported_pairs():
    ws = BinancePublicWSStream(["BTC/USDT", "ETH/USDT"])
    assert ws.stream_url == (
        "wss://data-stream.binance.vision/stream?streams="
        "btcusdt@miniTicker/btcusdt@bookTicker/ethusdt@miniTicker/ethusdt@bookTicker"
    )


@pytest.mark.asyncio
async def test_telegram_fetch_updates_long_polling():
    def handler(request: httpx.Request) -> httpx.Response:
        assert "getUpdates" in str(request.url)
        return httpx.Response(
            200,
            json={
                "ok": True,
                "result": [
                    {
                        "update_id": 101,
                        "message": {"chat": {"id": 999}, "text": "/status"},
                    }
                ],
            },
        )

    tg = TelegramSync(
        bot_token="123:TEST",
        chat_id="999",
        transport=httpx.MockTransport(handler),
    )
    updates = await tg.fetch_updates(offset=100, timeout=1)
    assert len(updates) == 1
    assert updates[0]["update_id"] == 101
