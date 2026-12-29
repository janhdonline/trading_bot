from __future__ import annotations

import asyncio
from typing import Any, Callable

import httpx


class TelegramSync:
    """Two-way Co-Pilot Telegram notifier, webhook & getUpdates long-polling (Demo Mode only)."""

    def __init__(
        self,
        bot_token: str = "",
        chat_id: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.bot_token = bot_token
        self.chat_id = chat_id
        self.transport = transport

    async def send_alert(
        self,
        text: str,
        reply_markup: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not self.bot_token or not self.chat_id:
            return {"ok": False, "error": "Telegram bot_token or chat_id not configured"}
        url = f"https://api.telegram.org/bot{self.bot_token}/sendMessage"
        payload: dict[str, Any] = {
            "chat_id": self.chat_id,
            "text": text[:4000],
            "parse_mode": "HTML",
        }
        if reply_markup:
            payload["reply_markup"] = reply_markup
        async with httpx.AsyncClient(timeout=5.0, transport=self.transport) as client:
            resp = await client.post(url, json=payload)
            if resp.status_code != 200:
                return {"ok": False, "error": f"HTTP {resp.status_code}"}
            return {"ok": True}

    async def send_copilot_dossier(
        self,
        *,
        dossier_id: str,
        symbol: str,
        verdict: str,
        entry: float,
        stop_loss: float,
        tp1: float,
        rr_ratio: float,
        confluence_score: float,
        tp2: float | None = None,
    ) -> dict[str, Any]:
        """Send an interactive Co-Pilot alert with 1-tap Approve / Reject buttons."""
        tp2_part = f" | TP2: <code>{tp2}</code>" if tp2 else ""
        text = (
            f"<b>[{verdict}] {symbol}</b> (DEMO v8.0)\n"
            f"Confluence: <b>{confluence_score:.1f}/100</b> | R:R: <b>1:{rr_ratio:.2f}</b>\n"
            f"Entry: <code>{entry}</code> | SL: <code>{stop_loss}</code> | "
            f"TP1: <code>{tp1}</code>{tp2_part}"
        )
        markup = {
            "inline_keyboard": [
                [
                    {"text": "Approve Demo Trade", "callback_data": f"approve:{dossier_id}"},
                    {"text": "Reject & Shadow", "callback_data": f"reject:{dossier_id}"},
                ]
            ]
        }
        return await self.send_alert(text, reply_markup=markup)

    async def handle_update(
        self,
        update: dict[str, Any],
        *,
        get_status_fn: Callable[[], str],
        get_scan_fn: Callable[[], str],
        get_positions_fn: Callable[[], str],
        trigger_kill_fn: Callable[[], str],
        on_decision_fn: Callable[[str, str], str],
        get_scan10_fn: Callable[[], Any] | None = None,
        get_orders_fn: Callable[[], str] | None = None,
        lock_be_fn: Callable[[], str] | None = None,
    ) -> dict[str, Any]:
        """Authorize sender chat_id and dispatch v8.0 Telegram commands & callbacks."""
        cb = update.get("callback_query")
        if cb:
            sender_chat = str(cb.get("message", {}).get("chat", {}).get("id", ""))
            if self.chat_id and sender_chat != str(self.chat_id):
                return {"ok": False, "error": "Unauthorized chat_id"}
            data = str(cb.get("data", ""))
            if ":" in data:
                action, dossier_id = data.split(":", 1)
                if action in ("approve", "reject"):
                    reply = on_decision_fn(action, dossier_id)
                    await self.send_alert(reply)
                    return {"ok": True, "action": action, "reply": reply}
            return {"ok": False, "error": "Unknown callback_data"}

        msg = update.get("message", {})
        sender_chat = str(msg.get("chat", {}).get("id", ""))
        if self.chat_id and sender_chat != str(self.chat_id):
            return {"ok": False, "error": "Unauthorized chat_id"}

        text = str(msg.get("text", "")).strip()
        cmd = text.split()[0].lower().split("@")[0] if text else ""
        if cmd == "/status":
            reply = get_status_fn()
        elif cmd == "/scan":
            reply = get_scan_fn()
        elif cmd == "/scan10":
            raw_res = get_scan10_fn() if get_scan10_fn is not None else get_scan_fn()
            reply = await raw_res if asyncio.iscoroutine(raw_res) else str(raw_res)
        elif cmd == "/positions":
            reply = get_positions_fn()
        elif cmd == "/orders":
            reply = get_orders_fn() if get_orders_fn is not None else "No armed trigger orders."
        elif cmd == "/be":
            reply = lock_be_fn() if lock_be_fn is not None else "No open positions to lock BE."
        elif cmd == "/kill":
            reply = trigger_kill_fn()
        else:
            reply = "Commands: /status, /scan, /scan10, /positions, /orders, /be, /kill"

        await self.send_alert(reply)
        return {"ok": True, "command": cmd, "reply": reply}

    async def fetch_updates(self, offset: int = 0, timeout: int = 10) -> list[dict[str, Any]]:
        """Fetch incoming Telegram updates via getUpdates (no public HTTPS webhook required)."""
        if not self.bot_token:
            return []
        url = f"https://api.telegram.org/bot{self.bot_token}/getUpdates"
        params = {"offset": offset, "timeout": timeout}
        async with httpx.AsyncClient(
            timeout=float(timeout + 5), transport=self.transport
        ) as client:
            resp = await client.get(url, params=params)
            if resp.status_code != 200:
                return []
            data = resp.json()
            if not data.get("ok"):
                return []
            return list(data.get("result", []))

    async def poll_updates_loop(
        self,
        *,
        get_status_fn: Callable[[], str],
        get_scan_fn: Callable[[], str],
        get_positions_fn: Callable[[], str],
        trigger_kill_fn: Callable[[], str],
        on_decision_fn: Callable[[str, str], str],
        get_scan10_fn: Callable[[], Any] | None = None,
        get_orders_fn: Callable[[], str] | None = None,
        lock_be_fn: Callable[[], str] | None = None,
        poll_sleep_sec: float = 2.0,
    ) -> None:
        """Continuously poll Telegram getUpdates while bot_token is configured."""
        offset = 0
        while True:
            try:
                if not self.bot_token:
                    await asyncio.sleep(10.0)
                    continue
                updates = await self.fetch_updates(offset=offset, timeout=10)
                for upd in updates:
                    upd_id = int(upd.get("update_id", 0))
                    if upd_id >= offset:
                        offset = upd_id + 1
                    await self.handle_update(
                        upd,
                        get_status_fn=get_status_fn,
                        get_scan_fn=get_scan_fn,
                        get_positions_fn=get_positions_fn,
                        trigger_kill_fn=trigger_kill_fn,
                        on_decision_fn=on_decision_fn,
                        get_scan10_fn=get_scan10_fn,
                        get_orders_fn=get_orders_fn,
                        lock_be_fn=lock_be_fn,
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                await asyncio.sleep(5.0)
            await asyncio.sleep(poll_sleep_sec)
