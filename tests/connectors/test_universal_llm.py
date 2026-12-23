import json

import httpx
import pytest
from cryptography.fernet import Fernet

from connectors.llm.universal_llm import LLMHoldError, LLMSettings, UniversalLLMClient


@pytest.mark.asyncio
async def test_universal_llm_fernet_encrypt_hot_reload_and_safe_hold(tmp_path):
    master_key = Fernet.generate_key().decode()
    cfg_path = tmp_path / "llm_config_enc.json"

    # Unconfigured initially -> UNCONFIGURED_SAFE_HOLD
    client = UniversalLLMClient(config_path=cfg_path, master_key=master_key)
    assert client.status == "UNCONFIGURED_SAFE_HOLD"
    with pytest.raises(LLMHoldError) as exc_info:
        await client.complete_json("sys", "user")
    assert exc_info.value.status == "UNCONFIGURED_SAFE_HOLD"

    # Save encrypted settings -> hot reload -> masked key
    masked = client.save_and_reload(
        LLMSettings(
            provider="openrouter",
            base_url="https://openrouter.ai/api/v1",
            api_key="sk-or-secret-12345678",
        )
    )
    assert masked["api_key"] == "sk-••••5678"
    assert "12345678" not in cfg_path.read_text(encoding="utf-8")
    assert client.status == "ACTIVE"


@pytest.mark.asyncio
async def test_universal_llm_outage_recovery_and_backoff(tmp_path):
    master_key = Fernet.generate_key().decode()
    cfg_path = tmp_path / "llm_config_enc.json"
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        if calls["count"] < 2:
            return httpx.Response(503, json={"error": "overloaded"})
        return httpx.Response(
            200,
            json={"choices": [{"message": {"content": json.dumps({"ok": True})}}]},
        )

    client = UniversalLLMClient(
        config_path=cfg_path,
        master_key=master_key,
        transport=httpx.MockTransport(handler),
    )
    client.save_and_reload(LLMSettings(api_key="sk-test-9999"))
    res = await client.complete_json("sys", "user")
    assert res == {"ok": True}
    assert calls["count"] == 2
