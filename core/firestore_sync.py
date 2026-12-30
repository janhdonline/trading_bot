from __future__ import annotations

import os
import time
from pathlib import Path
from typing import Any

import httpx

from core.db import db_session, init_db

METADATA_TOKEN_URL = (
    "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token"
)


def _encode_value(val: Any) -> dict[str, Any]:
    if val is None:
        return {"nullValue": None}
    if isinstance(val, bool):
        return {"booleanValue": val}
    if isinstance(val, int):
        return {"integerValue": str(val)}
    if isinstance(val, float):
        return {"doubleValue": val}
    return {"stringValue": str(val)}


def _decode_value(raw: dict[str, Any]) -> Any:
    if "nullValue" in raw:
        return None
    if "booleanValue" in raw:
        return bool(raw["booleanValue"])
    if "integerValue" in raw:
        return int(raw["integerValue"])
    if "doubleValue" in raw:
        return float(raw["doubleValue"])
    if "stringValue" in raw:
        return str(raw["stringValue"])
    return None


def encode_fields(payload: dict[str, Any]) -> dict[str, Any]:
    return {str(k): _encode_value(v) for k, v in payload.items()}


def decode_fields(fields: dict[str, Any]) -> dict[str, Any]:
    return {str(k): _decode_value(v) for k, v in (fields or {}).items()}


class FirestoreSync:
    """Zero-extra-dependency Firestore Enterprise REST sync via Cloud Run IAM Metadata token.

    Mirrors `system_state`, `demo_positions`, and `trade_journal` so Demo Positions,
    Trade Journal, and Kill-Switch survive Cloud Run cold starts/scale-to-zero.
    Gracefully no-ops offline or when `FIRESTORE_PROJECT_ID` / `FIRESTORE_DATABASE_ID`
    are not configured.
    """

    def __init__(
        self,
        project_id: str | None = None,
        database_id: str | None = None,
        timeout_sec: float = 3.0,
        *,
        require_restore_first: bool = False,
    ) -> None:
        self.project_id = (
            project_id if project_id is not None else os.getenv("FIRESTORE_PROJECT_ID", "")
        ).strip()
        self.database_id = (
            database_id if database_id is not None else os.getenv("FIRESTORE_DATABASE_ID", "")
        ).strip()
        self.timeout_sec = timeout_sec
        self._cached_token: str = ""
        self._token_expiry: float = 0.0
        # Cloud-First Restore Lock: in production, block cloud writes until startup restore finishes
        self._restore_completed: bool = (not self.enabled) or (not require_restore_first)

    @property
    def enabled(self) -> bool:
        return bool(self.project_id and self.database_id)

    @property
    def restore_completed(self) -> bool:
        return self._restore_completed

    @property
    def base_url(self) -> str:
        return (
            f"https://firestore.googleapis.com/v1/projects/{self.project_id}"
            f"/databases/{self.database_id}/documents"
        )

    def _get_access_token(self) -> str | None:
        static_tok = os.getenv("FIRESTORE_ACCESS_TOKEN", "").strip()
        if static_tok:
            return static_tok
        now = time.time()
        if self._cached_token and now < self._token_expiry:
            return self._cached_token
        try:
            with httpx.Client(timeout=1.5) as client:
                resp = client.get(METADATA_TOKEN_URL, headers={"Metadata-Flavor": "Google"})
                if resp.status_code != 200:
                    return None
                data = resp.json()
                tok = str(data.get("access_token", ""))
                expires_in = float(data.get("expires_in", 300))
                if tok:
                    self._cached_token = tok
                    self._token_expiry = now + max(30.0, expires_in - 60.0)
                    return tok
        except Exception:
            return None
        return None

    def upsert_doc(
        self,
        collection: str,
        doc_id: str,
        payload: dict[str, Any],
        *,
        allow_before_restore: bool = False,
    ) -> bool:
        if not self.enabled or not doc_id:
            return False
        if not self._restore_completed and not allow_before_restore:
            return False
        token = self._get_access_token()
        if not token:
            return False
        safe_id = str(doc_id).replace("/", "_")
        url = f"{self.base_url}/{collection}/{safe_id}"
        try:
            with httpx.Client(timeout=self.timeout_sec) as client:
                resp = client.patch(
                    url,
                    headers={"Authorization": f"Bearer {token}"},
                    json={"fields": encode_fields(payload)},
                )
                return resp.status_code in (200, 201)
        except Exception:
            return False

    def list_docs(self, collection: str, page_size: int = 200) -> list[dict[str, Any]]:
        if not self.enabled:
            return []
        token = self._get_access_token()
        if not token:
            return []
        url = f"{self.base_url}/{collection}"
        try:
            with httpx.Client(timeout=self.timeout_sec) as client:
                resp = client.get(
                    url,
                    headers={"Authorization": f"Bearer {token}"},
                    params={"pageSize": page_size},
                )
                if resp.status_code != 200:
                    return []
                docs = resp.json().get("documents") or []
                return [decode_fields(d.get("fields", {})) for d in docs if isinstance(d, dict)]
        except Exception:
            return []

    def restore_into_sqlite(self, db_path: str | Path) -> dict[str, int]:
        """Hydrate local SQLite from Firestore on cold start. Safe no-op if disabled/offline."""
        counts = {
            "system_state": 0,
            "demo_positions": 0,
            "trade_journal": 0,
            "price_alerts": 0,
            "pending_orders": 0,
        }
        if not self.enabled:
            self._restore_completed = True
            return counts
        init_db(db_path)

        state_docs = self.list_docs("system_state")
        pos_docs = self.list_docs("demo_positions")
        journal_docs = self.list_docs("trade_journal")
        alert_docs = self.list_docs("price_alerts")
        order_docs = self.list_docs("pending_orders")

        with db_session(db_path) as conn:
            for d in state_docs:
                if d.get("key") is None or d.get("value") is None:
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO system_state (key, value, updated_at)
                    VALUES (?, ?, ?)
                    """,
                    (str(d["key"]), str(d["value"]), str(d.get("updated_at") or "")),
                )
                counts["system_state"] += 1

            for d in pos_docs:
                if not d.get("id") or not d.get("symbol"):
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO demo_positions (
                        id, symbol, side, entry_price, stop_loss, take_profit_1,
                        take_profit_2, tp1_hit, qty, notional_usd, risk_usd, risk_pct,
                        status, exit_price, realized_pnl_usd, fees_paid_usd, opened_at, closed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(d["id"]),
                        str(d["symbol"]),
                        str(d.get("side") or "LONG"),
                        float(d.get("entry_price") or 0.0),
                        float(d.get("stop_loss") or 0.0),
                        float(d.get("take_profit_1") or 0.0),
                        float(d["take_profit_2"]) if d.get("take_profit_2") is not None else None,
                        int(d.get("tp1_hit") or 0),
                        float(d.get("qty") or 0.0),
                        float(d.get("notional_usd") or 0.0),
                        float(d.get("risk_usd") or 0.0),
                        float(d.get("risk_pct") or 0.0),
                        str(d.get("status") or "OPEN"),
                        float(d["exit_price"]) if d.get("exit_price") is not None else None,
                        float(d.get("realized_pnl_usd") or 0.0),
                        float(d.get("fees_paid_usd") or 0.0),
                        str(d.get("opened_at") or ""),
                        str(d["closed_at"]) if d.get("closed_at") is not None else None,
                    ),
                )
                counts["demo_positions"] += 1

            for d in journal_docs:
                if not d.get("id") or not d.get("symbol"):
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO trade_journal (
                        id, symbol, verdict, side, status, regime,
                        entry_price, stop_loss, take_profit_1, rr_ratio,
                        position_size_usd, risk_amount_usd, confidence,
                        summary, plugin_votes_json, outcome_1h_pct, outcome_6h_pct,
                        outcome_24h_pct, autopsy_lesson, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(d["id"]),
                        str(d["symbol"]),
                        str(d.get("verdict") or "WAIT"),
                        str(d.get("side") or "NONE"),
                        str(d.get("status") or "APPROVED_DEMO"),
                        str(d.get("regime") or "UNKNOWN"),
                        float(d.get("entry_price") or 0.0),
                        float(d.get("stop_loss") or 0.0),
                        float(d.get("take_profit_1") or 0.0),
                        float(d.get("rr_ratio") or 0.0),
                        float(d.get("position_size_usd") or 0.0),
                        float(d.get("risk_amount_usd") or 0.0),
                        int(d.get("confidence") or 0),
                        str(d.get("summary") or ""),
                        (
                            str(d["plugin_votes_json"])
                            if d.get("plugin_votes_json") is not None
                            else None
                        ),
                        float(d["outcome_1h_pct"]) if d.get("outcome_1h_pct") is not None else None,
                        float(d["outcome_6h_pct"]) if d.get("outcome_6h_pct") is not None else None,
                        (
                            float(d["outcome_24h_pct"])
                            if d.get("outcome_24h_pct") is not None
                            else None
                        ),
                        str(d["autopsy_lesson"]) if d.get("autopsy_lesson") is not None else None,
                        str(d.get("created_at") or ""),
                    ),
                )
                counts["trade_journal"] += 1

            for d in alert_docs:
                if not d.get("id") or not d.get("symbol"):
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO price_alerts (
                        id, symbol, condition, target_price, note, status,
                        created_at, triggered_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(d["id"]),
                        str(d["symbol"]),
                        str(d.get("condition") or "ABOVE"),
                        float(d.get("target_price") or 0.0),
                        str(d.get("note") or ""),
                        str(d.get("status") or "ACTIVE"),
                        str(d.get("created_at") or ""),
                        str(d["triggered_at"]) if d.get("triggered_at") is not None else None,
                    ),
                )
                counts["price_alerts"] += 1

            for d in order_docs:
                if not d.get("id") or not d.get("symbol"):
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO pending_orders (
                        id, symbol, side, trigger_condition, trigger_price,
                        stop_loss, take_profit_1, take_profit_2, invalidation_price,
                        equity_usd, risk_pct, status, note, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(d["id"]),
                        str(d["symbol"]),
                        str(d.get("side") or "LONG"),
                        str(d.get("trigger_condition") or "BELOW"),
                        float(d.get("trigger_price") or 0.0),
                        float(d.get("stop_loss") or 0.0),
                        float(d.get("take_profit_1") or 0.0),
                        float(d["take_profit_2"]) if d.get("take_profit_2") is not None else None,
                        float(d.get("invalidation_price") or 0.0),
                        float(d.get("equity_usd") or 10000.0),
                        float(d.get("risk_pct") or 0.005),
                        str(d.get("status") or "ARMED"),
                        str(d.get("note") or ""),
                        str(d.get("created_at") or ""),
                        str(d.get("updated_at") or d.get("created_at") or ""),
                    ),
                )
                counts["pending_orders"] += 1

            intent_docs = self.list_docs("live_order_intents")
            counts["live_order_intents"] = 0
            for d in intent_docs:
                if not d.get("client_order_id") or not d.get("symbol"):
                    continue
                conn.execute(
                    """
                    INSERT OR REPLACE INTO live_order_intents (
                        client_order_id, dossier_id, symbol, mode, quote_order_qty,
                        executed_qty, avg_fill_price, stop_loss, take_profit_1, take_profit_2,
                        oco1_list_id, oco2_list_id, tp1_shifted_be, status, note,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(d["client_order_id"]),
                        str(d.get("dossier_id") or ""),
                        str(d["symbol"]),
                        str(d.get("mode") or "BINANCE_TESTNET"),
                        float(d.get("quote_order_qty") or 0.0),
                        float(d.get("executed_qty") or 0.0),
                        float(d.get("avg_fill_price") or 0.0),
                        float(d.get("stop_loss") or 0.0),
                        float(d.get("take_profit_1") or 0.0),
                        float(d["take_profit_2"]) if d.get("take_profit_2") is not None else None,
                        str(d["oco1_list_id"]) if d.get("oco1_list_id") else None,
                        str(d["oco2_list_id"]) if d.get("oco2_list_id") else None,
                        int(d.get("tp1_shifted_be") or 0),
                        str(d.get("status") or "INTENT_PENDING"),
                        str(d.get("note") or ""),
                        str(d.get("created_at") or ""),
                        str(d.get("updated_at") or d.get("created_at") or ""),
                    ),
                )
                counts["live_order_intents"] += 1

        self._restore_completed = True
        return counts
