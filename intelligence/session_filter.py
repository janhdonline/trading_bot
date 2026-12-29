from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from zoneinfo import ZoneInfo

TZ_LONDON = ZoneInfo("Europe/London")
TZ_NY = ZoneInfo("America/New_York")
TZ_DHAKA = ZoneInfo("Asia/Dhaka")


def format_bst(dt_utc: datetime | None = None) -> str:
    """Format UTC datetime in Bangladesh Standard Time (UTC+6)."""
    dt = dt_utc or datetime.now(timezone.utc)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(TZ_DHAKA).strftime("%Y-%m-%d %H:%M BST")


class SessionFilter:
    """DST-aware ICT London/NY Killzone & Weekend Chop evaluator."""

    def evaluate(self, now_utc: datetime | None = None) -> dict[str, Any]:
        dt = now_utc or datetime.now(timezone.utc)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)

        lon = dt.astimezone(TZ_LONDON)
        ny = dt.astimezone(TZ_NY)
        bst_str = format_bst(dt)

        # Weekend Chop: Saturday all day, Sunday until NY Futures Open (18:00 NY local)
        is_weekend = dt.weekday() == 5 or (dt.weekday() == 6 and ny.hour < 18)
        if is_weekend:
            return {
                "session_name": "WEEKEND_CHOP",
                "killzone": "NONE",
                "is_killzone": False,
                "is_weekend_chop": True,
                "soft_downgrade": "WEEKEND_CHOP",
                "score_adjustment": -5.0,
                "timestamp_bst": bst_str,
                "london_local": lon.strftime("%H:%M"),
                "ny_local": ny.strftime("%H:%M"),
            }

        in_london_kz = 7 <= lon.hour < 11
        in_ny_kz = 8 <= ny.hour < 12
        in_ny_pm = 13 <= ny.hour < 16

        if in_london_kz and in_ny_kz:
            kz = "LONDON_NY_OVERLAP"
            sess = "LONDON_NY_OVERLAP"
            is_kz = True
            adj = 6.0
        elif in_london_kz:
            kz = "LONDON_KILLZONE"
            sess = "LONDON_OPEN"
            is_kz = True
            adj = 5.0
        elif in_ny_kz:
            kz = "NY_KILLZONE"
            sess = "NY_AM_KILLZONE"
            is_kz = True
            adj = 5.0
        elif in_ny_pm:
            kz = "NONE"
            sess = "NY_PM"
            is_kz = False
            adj = 1.0
        elif 0 <= dt.hour < 7:
            kz = "NONE"
            sess = "ASIA_RANGE"
            is_kz = False
            adj = 0.0
        else:
            kz = "NONE"
            sess = "INTER_SESSION"
            is_kz = False
            adj = 0.0

        return {
            "session_name": sess,
            "killzone": kz,
            "is_killzone": is_kz,
            "is_weekend_chop": False,
            "soft_downgrade": None,
            "score_adjustment": adj,
            "timestamp_bst": bst_str,
            "london_local": lon.strftime("%H:%M"),
            "ny_local": ny.strftime("%H:%M"),
        }
