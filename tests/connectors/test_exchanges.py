from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from connectors.exchanges.binance_spot import BinanceSpotDemoExchange
from connectors.exchanges.bybit_demo import BybitDemoExchange


@pytest.mark.asyncio
async def test_bybit_demo_uses_enable_demo_trading_not_sandbox():
    mock_client = MagicMock()
    mock_client.fetch_ticker = AsyncMock(
        return_value={"bid": 95000.0, "ask": 95010.0, "last": 95005.0}
    )
    mock_client.fetch_ohlcv = AsyncMock(
        return_value=[[1700000000000, 94000.0, 95500.0, 93500.0, 95005.0, 120.0]]
    )
    mock_client.fetch_funding_rate = AsyncMock(return_value={"fundingRate": 0.0001})
    mock_client.close = AsyncMock()

    with patch("connectors.exchanges.bybit_demo.ccxt.bybit", return_value=mock_client):
        ex = BybitDemoExchange()
        snap = await ex.fetch_snapshot("BTC/USDT")
        mock_client.enable_demo_trading.assert_called_once_with(True)
        mock_client.set_sandbox_mode.assert_not_called()
        assert snap.symbol == "BTC/USDT"
        assert snap.funding_rate == 0.0001


@pytest.mark.asyncio
async def test_binance_spot_tracks_used_weight():
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/v3/ping":
            return httpx.Response(200, json={}, headers={"X-MBX-USED-WEIGHT-1M": "42"})
        return httpx.Response(404)

    ex = BinanceSpotDemoExchange(transport=httpx.MockTransport(handler))
    res = await ex.test_connection()
    assert res["ok"] is True
    assert ex.last_used_weight == 42
