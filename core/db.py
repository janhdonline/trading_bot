from __future__ import annotations

import sys
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

try:
    import sqlite3
except ImportError:
    import pysqlite3 as sqlite3  # type: ignore[no-redef]

    sys.modules["sqlite3"] = sqlite3

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS system_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS trade_journal (
    id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    verdict TEXT NOT NULL,
    side TEXT NOT NULL DEFAULT 'NONE',
    status TEXT NOT NULL, -- APPROVED_DEMO | REJECTED_SHADOW | CLOSED
    regime TEXT NOT NULL,
    entry_price REAL NOT NULL,
    stop_loss REAL NOT NULL,
    take_profit_1 REAL NOT NULL,
    rr_ratio REAL NOT NULL,
    position_size_usd REAL NOT NULL,
    risk_amount_usd REAL NOT NULL,
    confidence INTEGER NOT NULL,
    summary TEXT NOT NULL,
    plugin_votes_json TEXT,
    outcome_1h_pct REAL,
    outcome_6h_pct REAL,
    outcome_24h_pct REAL,
    autopsy_lesson TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_trade_journal_symbol_regime
    ON trade_journal(symbol, regime);

CREATE TABLE IF NOT EXISTS demo_positions (
    id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL,
    entry_price REAL NOT NULL,
    stop_loss REAL NOT NULL,
    take_profit_1 REAL NOT NULL,
    take_profit_2 REAL,
    tp1_hit INTEGER NOT NULL DEFAULT 0,
    qty REAL NOT NULL,
    notional_usd REAL NOT NULL,
    risk_usd REAL NOT NULL,
    risk_pct REAL NOT NULL,
    status TEXT NOT NULL, -- OPEN | CLOSED
    exit_price REAL,
    realized_pnl_usd REAL DEFAULT 0.0,
    fees_paid_usd REAL NOT NULL DEFAULT 0.0,
    opened_at TEXT NOT NULL,
    closed_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_demo_positions_status
    ON demo_positions(status);

CREATE TABLE IF NOT EXISTS price_alerts (
    id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    condition TEXT NOT NULL, -- ABOVE | BELOW
    target_price REAL NOT NULL,
    note TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL DEFAULT 'ACTIVE', -- ACTIVE | TRIGGERED | CANCELED
    created_at TEXT NOT NULL,
    triggered_at TEXT
);

CREATE INDEX IF NOT EXISTS idx_price_alerts_status
    ON price_alerts(status);

CREATE TABLE IF NOT EXISTS pending_orders (
    id TEXT PRIMARY KEY,
    symbol TEXT NOT NULL,
    side TEXT NOT NULL, -- LONG | SHORT
    trigger_condition TEXT NOT NULL, -- ABOVE | BELOW
    trigger_price REAL NOT NULL,
    stop_loss REAL NOT NULL,
    take_profit_1 REAL NOT NULL,
    take_profit_2 REAL,
    invalidation_price REAL NOT NULL,
    equity_usd REAL NOT NULL DEFAULT 10000.0,
    risk_pct REAL NOT NULL DEFAULT 0.005,
    status TEXT NOT NULL DEFAULT 'ARMED', -- ARMED | FILLED | INVALIDATED | EXPIRED | CANCELED
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_pending_orders_status
    ON pending_orders(status);

CREATE TABLE IF NOT EXISTS live_order_intents (
    client_order_id TEXT PRIMARY KEY,
    dossier_id TEXT NOT NULL,
    symbol TEXT NOT NULL,
    mode TEXT NOT NULL,
    quote_order_qty REAL NOT NULL,
    executed_qty REAL NOT NULL DEFAULT 0.0,
    avg_fill_price REAL NOT NULL DEFAULT 0.0,
    stop_loss REAL NOT NULL,
    take_profit_1 REAL NOT NULL,
    take_profit_2 REAL,
    oco1_list_id TEXT,
    oco2_list_id TEXT,
    tp1_shifted_be INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'INTENT_PENDING',
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_live_order_intents_status
    ON live_order_intents(status);
"""


def get_connection(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path), timeout=5.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_session(db_path: str | Path) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path: str | Path) -> None:
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(demo_positions);").fetchall()
        }
        if "take_profit_2" not in cols:
            conn.execute("ALTER TABLE demo_positions ADD COLUMN take_profit_2 REAL;")
        if "tp1_hit" not in cols:
            conn.execute(
                "ALTER TABLE demo_positions ADD COLUMN tp1_hit INTEGER NOT NULL DEFAULT 0;"
            )
        if "fees_paid_usd" not in cols:
            conn.execute(
                "ALTER TABLE demo_positions ADD COLUMN fees_paid_usd REAL NOT NULL DEFAULT 0.0;"
            )
        j_cols = {
            row["name"]
            for row in conn.execute("PRAGMA table_info(trade_journal);").fetchall()
        }
        if "side" not in j_cols:
            conn.execute(
                "ALTER TABLE trade_journal ADD COLUMN side TEXT NOT NULL DEFAULT 'NONE';"
            )
        if "plugin_votes_json" not in j_cols:
            conn.execute("ALTER TABLE trade_journal ADD COLUMN plugin_votes_json TEXT;")
