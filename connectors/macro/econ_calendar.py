from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

FF_THISWEEK_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"
CACHE_STATE_KEY = "econ_calendar_cache_v9"


def _parse_iso_utc(raw: str) -> datetime | None:
    txt = str(raw or "").strip()
    if not txt:
        return None
    try:
        dt = datetime.fromisoformat(txt.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.astimezone(timezone.utc)
    except Exception:
        return None


class EconomicCalendarFeed:
    """Forex Factory USD economic calendar with 6h Firestore cache & local JSON fallback."""

    def __init__(
        self,
        events_path: str | Path = "config/events_calendar.json",
        state_store: Any = None,
        ttl_sec: float = 21600.0,
        timeout_sec: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.events_path = Path(events_path)
        self.state_store = state_store
        self.ttl_sec = ttl_sec
        self.timeout_sec = timeout_sec
        self.transport = transport
        self._mem_events: list[dict[str, Any]] | None = None
        self._mem_cached_at: datetime | None = None

    def _load_local_fallback(self) -> list[dict[str, Any]]:
        if not self.events_path.exists():
            return []
        try:
            data = json.loads(self.events_path.read_text(encoding="utf-8"))
            out: list[dict[str, Any]] = []
            for ev in data.get("events", []):
                dt = _parse_iso_utc(str(ev.get("timestamp_utc", "")))
                if dt is None:
                    continue
                out.append(
                    {
                        "name": str(ev.get("name") or "USD Macro Event"),
                        "country": "USD",
                        "impact": str(ev.get("impact") or "HIGH").upper(),
                        "timestamp_utc": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                        "source": "local_calendar",
                    }
                )
            return out
        except Exception:
            return []

    def _load_persisted_cache(self, now: datetime) -> list[dict[str, Any]] | None:
        if self.state_store is None or not hasattr(self.state_store, "get_system_state"):
            return None
        raw = self.state_store.get_system_state(CACHE_STATE_KEY)
        if not raw:
            return None
        try:
            doc = json.loads(raw)
            cached_dt = _parse_iso_utc(str(doc.get("cached_at") or ""))
            if cached_dt is None:
                return None
            age_sec = (now - cached_dt).total_seconds()
            if age_sec > self.ttl_sec or age_sec < -300:
                return None
            events = doc.get("events")
            if isinstance(events, list) and events:
                return events
        except Exception:
            return None
        return None

    def _save_persisted_cache(self, events: list[dict[str, Any]], now: datetime) -> None:
        if self.state_store is None or not hasattr(self.state_store, "set_system_state"):
            return
        try:
            blob = json.dumps(
                {"cached_at": now.isoformat(), "events": events},
                separators=(",", ":"),
            )
            self.state_store.set_system_state(CACHE_STATE_KEY, blob)
        except Exception:
            pass

    @staticmethod
    def _merge_events(
        primary: list[dict[str, Any]], fallback: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        seen: set[tuple[str, str]] = set()
        merged: list[dict[str, Any]] = []
        for item in [*primary, *fallback]:
            ts = str(item.get("timestamp_utc") or "")
            nm = str(item.get("name") or "").strip()
            if not ts or not nm:
                continue
            dedupe_key = (nm.lower()[:14], ts[:13])
            if dedupe_key in seen:
                continue
            seen.add(dedupe_key)
            merged.append(item)
        merged.sort(key=lambda x: str(x["timestamp_utc"]))
        return merged

    async def get_events(self, now_utc: datetime | None = None) -> list[dict[str, Any]]:
        now = now_utc or datetime.now(timezone.utc)
        if (
            self._mem_events is not None
            and self._mem_cached_at is not None
            and 0 <= (now - self._mem_cached_at).total_seconds() < self.ttl_sec
        ):
            return self._mem_events

        local_events = self._load_local_fallback()
        persisted = self._load_persisted_cache(now)
        if persisted is not None:
            merged = self._merge_events(persisted, local_events)
            self._mem_events = merged
            self._mem_cached_at = now
            return merged

        live_usd: list[dict[str, Any]] = []
        if self.transport is not None or not os.environ.get("PYTEST_CURRENT_TEST"):
            try:
                async with httpx.AsyncClient(
                    timeout=self.timeout_sec, transport=self.transport
                ) as client:
                    resp = await client.get(
                        FF_THISWEEK_URL, headers={"User-Agent": "ApexQuantLab/9.0"}
                    )
                    if resp.status_code == 200:
                        rows = resp.json()
                        if isinstance(rows, list):
                            for r in rows:
                                if not isinstance(r, dict):
                                    continue
                                ctry = str(r.get("country") or r.get("currency") or "").upper()
                                if ctry != "USD":
                                    continue
                                imp_raw = str(r.get("impact") or "").strip().upper()
                                if imp_raw not in ("HIGH", "MEDIUM", "LOW"):
                                    continue
                                dt = _parse_iso_utc(str(r.get("date") or ""))
                                if dt is None:
                                    continue
                                live_usd.append(
                                    {
                                        "name": str(r.get("title") or "USD Event").strip(),
                                        "country": "USD",
                                        "impact": imp_raw,
                                        "timestamp_utc": dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                                        "source": "forexfactory_json",
                                    }
                                )
            except Exception:
                live_usd = []

        if live_usd:
            self._save_persisted_cache(live_usd, now)

        merged = self._merge_events(live_usd, local_events)
        self._mem_events = merged
        self._mem_cached_at = now
        return merged

    async def check_blackout_window(
        self,
        now_utc: datetime | None = None,
        pre_minutes: float = 30.0,
        post_minutes: float = 15.0,
    ) -> dict[str, Any]:
        """Check -30m / +15m High-Impact USD macro blackout window."""
        now = now_utc or datetime.now(timezone.utc)
        events = await self.get_events(now_utc=now)
        active_event: str | None = None
        nearest_min: float | None = None
        upcoming: list[dict[str, Any]] = []

        for ev in events:
            if str(ev.get("impact")).upper() != "HIGH":
                continue
            dt = _parse_iso_utc(str(ev.get("timestamp_utc") or ""))
            if dt is None:
                continue
            diff_min = (dt - now).total_seconds() / 60.0
            in_win = (-post_minutes) <= diff_min <= pre_minutes
            if in_win and active_event is None:
                active_event = str(ev["name"])
                nearest_min = round(diff_min, 1)
            if diff_min >= -post_minutes:
                upcoming.append(
                    {
                        "name": ev["name"],
                        "impact": "HIGH",
                        "timestamp_utc": ev["timestamp_utc"],
                        "minutes_until": round(diff_min, 1),
                        "hours_until": round(diff_min / 60.0, 2),
                        "in_blackout": in_win,
                        "source": ev.get("source", "local_calendar"),
                    }
                )

        upcoming.sort(key=lambda x: float(x["minutes_until"]))
        if nearest_min is None and upcoming:
            nearest_min = float(upcoming[0]["minutes_until"])

        return {
            "in_blackout": active_event is not None,
            "active_event": active_event,
            "minutes_to_event": nearest_min,
            "upcoming_events": upcoming[:10],
        }
