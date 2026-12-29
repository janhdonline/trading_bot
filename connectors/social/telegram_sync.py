from __future__ import annotations

import asyncio
from typing import Any, Callable

import httpx


async def _call_maybe_async(fn: Callable[[], Any] | None, fallback: str) -> str:
    if fn is None:
        return fallback
    res = fn()
    if asyncio.iscoroutine(res):
        return str(await res)
    return str(res)


class TelegramSync:
    """Two-way Co-Pilot Telegram notifier, webhook & getUpdates long-polling (v9.0 Pro Desk)."""

    def __init__(
        self,
        bot_token: str = "",
        chat_id: str = "",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.bot_token = bot_token
        self.chat_id = str(chat_id or "").strip()
        self.transport = transport

    def _is_authorized_chat(self, sender_chat_id: Any) -> bool:
        configured = str(self.chat_id or "").strip()
        incoming = str(sender_chat_id or "").strip()
        return bool(configured and incoming and incoming == configured)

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
            f"<b>[{verdict}] {symbol}</b> (PRO DESK v9.0)\n"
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
        get_brief_fn: Callable[[], Any] | None = None,
        get_macro_fn: Callable[[], Any] | None = None,
        get_psych_fn: Callable[[], Any] | None = None,
        get_agents_fn: Callable[[], Any] | None = None,
        get_weekly_fn: Callable[[], Any] | None = None,
        get_live_status_fn: Callable[[], Any] | None = None,
    ) -> dict[str, Any]:
        """Strictly verify configured chat_id and dispatch v9.0 Telegram commands & callbacks."""
        cb = update.get("callback_query")
        if cb:
            sender_chat = cb.get("message", {}).get("chat", {}).get("id", "")
            if not self._is_authorized_chat(sender_chat):
                return {"ok": False, "error": "Unauthorized chat_id"}
            data = str(cb.get("data", ""))
            if ":" in data:
                action, dossier_id = data.split(":", 1)
                if action in ("approve", "reject"):
                    raw_dec = on_decision_fn(action, dossier_id)
                    reply = await raw_dec if asyncio.iscoroutine(raw_dec) else str(raw_dec)
                    await self.send_alert(reply)
                    return {"ok": True, "action": action, "reply": reply}
            return {"ok": False, "error": "Unknown callback_data"}

        msg = update.get("message", {})
        sender_chat = msg.get("chat", {}).get("id", "")
        if not self._is_authorized_chat(sender_chat):
            return {"ok": False, "error": "Unauthorized chat_id"}

        text = str(msg.get("text", "")).strip()
        cmd = text.split()[0].lower().split("@")[0] if text else ""
        if cmd == "/status":
            reply = get_status_fn()
        elif cmd == "/scan":
            reply = get_scan_fn()
        elif cmd == "/scan10":
            reply = await _call_maybe_async(get_scan10_fn, get_scan_fn())
        elif cmd == "/positions":
            reply = get_positions_fn()
        elif cmd == "/orders":
            reply = get_orders_fn() if get_orders_fn is not None else "No armed trigger orders."
        elif cmd == "/be":
            reply = lock_be_fn() if lock_be_fn is not None else "No open positions to lock BE."
        elif cmd == "/brief":
            reply = await _call_maybe_async(get_brief_fn, "Desk brief unavailable.")
        elif cmd == "/macro":
            reply = await _call_maybe_async(get_macro_fn, "Macro desk unavailable.")
        elif cmd == "/psych":
            reply = await _call_maybe_async(get_psych_fn, "Discipline guard unavailable.")
        elif cmd == "/agents":
            reply = await _call_maybe_async(get_agents_fn, "Agent heartbeats unavailable.")
        elif cmd == "/weekly":
            reply = await _call_maybe_async(get_weekly_fn, "Weekly audit unavailable.")
        elif cmd == "/live_status":
            reply = await _call_maybe_async(get_live_status_fn, "Live status unavailable.")
        elif cmd == "/kill":
            raw_kill = trigger_kill_fn()
            reply = await raw_kill if asyncio.iscoroutine(raw_kill) else str(raw_kill)
        else:
            reply = (
                "Commands: /brief, /macro, /psych, /agents, /weekly, /live_status, "
                "/status, /scan, /scan10, /positions, /orders, /be, /kill"
            )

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
        trigger_kill_fn: Callable[[], Any],
        on_decision_fn: Callable[[str, str], Any],
        get_scan10_fn: Callable[[], Any] | None = None,
        get_orders_fn: Callable[[], str] | None = None,
        lock_be_fn: Callable[[], str] | None = None,
        get_brief_fn: Callable[[], Any] | None = None,
        get_macro_fn: Callable[[], Any] | None = None,
        get_psych_fn: Callable[[], Any] | None = None,
        get_agents_fn: Callable[[], Any] | None = None,
        get_weekly_fn: Callable[[], Any] | None = None,
        get_live_status_fn: Callable[[], Any] | None = None,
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
                        get_brief_fn=get_brief_fn,
                        get_macro_fn=get_macro_fn,
                        get_psych_fn=get_psych_fn,
                        get_agents_fn=get_agents_fn,
                        get_weekly_fn=get_weekly_fn,
                        get_live_status_fn=get_live_status_fn,
                    )
            except asyncio.CancelledError:
                raise
            except Exception:
                await asyncio.sleep(5.0)
            await asyncio.sleep(poll_sleep_sec)
