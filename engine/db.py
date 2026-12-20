"""SQLite persistence layer for CSN100A index engine."""

from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .config import DB_FILE


SCHEMA_SQL = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS constituents (
    code TEXT PRIMARY KEY,
    seq INTEGER NOT NULL,
    name TEXT NOT NULL,
    sector TEXT NOT NULL,
    sub_segment TEXT NOT NULL,
    initial_weight REAL NOT NULL,
    current_weight REAL NOT NULL,
    ew_weight REAL NOT NULL,
    purity REAL NOT NULL,
    pe_ttm REAL,
    dividend_yield REAL,
    board TEXT NOT NULL,
    limit_pct REAL NOT NULL,
    csi_l2 TEXT NOT NULL,
    is_s5_hub INTEGER NOT NULL DEFAULT 0,
    adj_shares REAL NOT NULL DEFAULT 0.0,
    weight_factor REAL NOT NULL DEFAULT 1.0,
    ew_shares REAL NOT NULL DEFAULT 0.0,
    active INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stock_daily (
    code TEXT NOT NULL,
    trade_date TEXT NOT NULL,
    open_raw REAL,
    high_raw REAL,
    low_raw REAL,
    close_raw REAL,
    open_hfq REAL,
    high_hfq REAL,
    low_hfq REAL,
    close_hfq REAL,
    volume REAL,
    amount REAL,
    prev_close REAL,
    float_mcap_yi REAL,
    total_mcap_yi REAL,
    turnover_pct REAL,
    is_suspended INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (code, trade_date)
);

CREATE INDEX IF NOT EXISTS idx_stock_daily_date ON stock_daily(trade_date);

CREATE TABLE IF NOT EXISTS index_daily (
    trade_date TEXT PRIMARY KEY,
    open_price REAL NOT NULL,
    high_price REAL NOT NULL,
    low_price REAL NOT NULL,
    close_price REAL NOT NULL,
    open_tr REAL NOT NULL,
    high_tr REAL NOT NULL,
    low_tr REAL NOT NULL,
    close_tr REAL NOT NULL,
    open_ew REAL NOT NULL,
    high_ew REAL NOT NULL,
    low_ew REAL NOT NULL,
    close_ew REAL NOT NULL,
    turnover_yi REAL NOT NULL DEFAULT 0.0,
    up_count INTEGER NOT NULL DEFAULT 0,
    flat_count INTEGER NOT NULL DEFAULT 0,
    down_count INTEGER NOT NULL DEFAULT 0,
    valid_count INTEGER NOT NULL DEFAULT 100,
    divisor_price REAL NOT NULL,
    divisor_tr REAL NOT NULL,
    divisor_ew REAL NOT NULL,
    is_backfill INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS index_intraday_5m (
    trade_date TEXT NOT NULL,
    bar_time TEXT NOT NULL,
    price_point REAL NOT NULL,
    tr_point REAL NOT NULL,
    ew_point REAL NOT NULL,
    cum_turnover_yi REAL NOT NULL DEFAULT 0.0,
    PRIMARY KEY (trade_date, bar_time)
);

CREATE TABLE IF NOT EXISTS divisor_ledger (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    effective_date TEXT NOT NULL,
    index_track TEXT NOT NULL,
    event_type TEXT NOT NULL,
    affected_code TEXT,
    affected_name TEXT,
    mcap_before REAL NOT NULL,
    mcap_after REAL NOT NULL,
    divisor_before REAL NOT NULL,
    divisor_after REAL NOT NULL,
    index_point_before REAL NOT NULL,
    index_point_after REAL NOT NULL,
    details_json TEXT,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_divisor_date ON divisor_ledger(effective_date);

CREATE TABLE IF NOT EXISTS resonance_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    trade_date TEXT NOT NULL,
    rule_id TEXT NOT NULL,
    rule_name TEXT NOT NULL,
    strength TEXT NOT NULL,
    status TEXT NOT NULL,
    index_point REAL NOT NULL,
    fib_level REAL,
    indicator_snapshot_json TEXT,
    message TEXT NOT NULL,
    UNIQUE(trade_date, rule_id)
);

CREATE TABLE IF NOT EXISTS meta_state (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def get_connection(db_path: Path | str = DB_FILE) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    return conn


def init_db(db_path: Path | str = DB_FILE) -> sqlite3.Connection:
    conn = get_connection(db_path)
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    return conn


def set_meta(conn: sqlite3.Connection, key: str, value: Any) -> None:
    payload = json.dumps(value, ensure_ascii=False)
    conn.execute(
        "INSERT INTO meta_state(key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, payload),
    )
    conn.commit()


def get_meta(conn: sqlite3.Connection, key: str, default: Any = None) -> Any:
    row = conn.execute("SELECT value FROM meta_state WHERE key = ?", (key,)).fetchone()
    if row is None:
        return default
    return json.loads(row["value"])
