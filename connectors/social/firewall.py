from __future__ import annotations

import re

_CLOSING_TAG_RE = re.compile(r"<\s*/\s*untrusted_market_data\s*>", re.IGNORECASE)
_OPENING_TAG_RE = re.compile(r"<\s*untrusted_market_data\s*>", re.IGNORECASE)
_WHITESPACE_RE = re.compile(r"\s+")


def sanitize_market_text(raw: str, max_len: int = 280) -> str:
    """Strip/escape injection tags and normalize untrusted external market text."""
    cleaned = _CLOSING_TAG_RE.sub("[/untrusted_market_data]", raw)
    cleaned = _OPENING_TAG_RE.sub("[untrusted_market_data]", cleaned)
    cleaned = _WHITESPACE_RE.sub(" ", cleaned).strip()
    if len(cleaned) > max_len:
        cleaned = cleaned[: max_len - 3].rstrip() + "..."
    return cleaned


def wrap_untrusted_feed(items: list[str], max_items: int = 15) -> list[str]:
    """Deduplicate, sanitize, and wrap each item in <untrusted_market_data> tags."""
    seen: set[str] = set()
    wrapped: list[str] = []
    for raw in items:
        sanitized = sanitize_market_text(raw)
        if not sanitized:
            continue
        key = sanitized.lower()
        if key in seen:
            continue
        seen.add(key)
        wrapped.append(f"<untrusted_market_data>{sanitized}</untrusted_market_data>")
        if len(wrapped) >= max_items:
            break
    return wrapped
