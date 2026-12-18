"""SQLite store for signals, their outcomes and outgoing Telegram messages."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS signals (
    id INTEGER PRIMARY KEY,
    setup_key TEXT UNIQUE NOT NULL,
    symbol TEXT NOT NULL,
    direction TEXT NOT NULL,
    created_at TEXT NOT NULL,
    data_ts TEXT NOT NULL,
    source TEXT NOT NULL,
    entry_low REAL, entry_high REAL, entry REAL, stop REAL,
    targets TEXT NOT NULL,
    status TEXT NOT NULL,          -- pending, active, closed, cancelled
    valid_until TEXT NOT NULL,
    filled_at TEXT, closed_at TEXT,
    tp_hits INTEGER NOT NULL DEFAULT 0,
    stop_now REAL,
    remaining REAL NOT NULL DEFAULT 1.0,
    realised_r REAL NOT NULL DEFAULT 0.0,
    result_r REAL,
    close_reason TEXT,
    checked_to TEXT NOT NULL,
    details TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS messages (
    key TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    photo TEXT,
    reply_key TEXT,
    status TEXT NOT NULL,          -- queued, sending, sent, unconfirmed, failed
    telegram_id INTEGER,
    created_at TEXT NOT NULL,
    error TEXT
);
CREATE TABLE IF NOT EXISTS flags (key TEXT PRIMARY KEY, at TEXT NOT NULL);
"""


def iso(t: datetime) -> str:
    return t.astimezone(UTC).isoformat()


def parse(s: str) -> datetime:
    return datetime.fromisoformat(s)


class Store:
    def __init__(self, path: Path | str) -> None:
        if str(path) != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        # Second strategy (playbook) added 2026-12-18: older rows are ICT signals.
        cols = {r["name"] for r in self.db.execute("PRAGMA table_info(signals)")}
        if "strategy" not in cols:
            self.db.execute("ALTER TABLE signals ADD COLUMN strategy TEXT NOT NULL DEFAULT 'ICT'")
        # Anything mid-send when we last stopped may have arrived: never resend it.
        self.db.execute("UPDATE messages SET status='unconfirmed' WHERE status='sending'")
        self.db.commit()

    # --- flags (once-only events such as a session digest) ---
    def flag(self, key: str, now: datetime) -> bool:
        """Set a flag; False if it was already set."""
        try:
            self.db.execute("INSERT INTO flags VALUES (?, ?)", (key, iso(now)))
            self.db.commit()
            return True
        except sqlite3.IntegrityError:
            return False

    # --- signals ---
    def has_setup(self, key: str) -> bool:
        return self.db.execute("SELECT 1 FROM signals WHERE setup_key=?", (key,)).fetchone() is not None

    def add_signal(self, row: dict) -> int:
        row = dict(row)
        row["targets"] = json.dumps(row["targets"])
        row["details"] = json.dumps(row["details"], default=str)
        cols = ",".join(row)
        marks = ",".join("?" * len(row))
        cur = self.db.execute(f"INSERT INTO signals ({cols}) VALUES ({marks})", tuple(row.values()))
        self.db.commit()
        return int(cur.lastrowid)

    def open_signals(self, strategy: str | None = "ICT") -> list[sqlite3.Row]:
        """Open signals of one strategy (ICT by default, so the ICT limits never count playbook signals);
        strategy=None gives every strategy."""
        return self.db.execute(
            "SELECT * FROM signals WHERE status IN ('pending','active') AND (? IS NULL OR strategy=?) ORDER BY id",
            (strategy, strategy),
        ).fetchall()

    def update_signal(self, sid: int, **fields) -> None:
        sets = ",".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE signals SET {sets} WHERE id=?", (*fields.values(), sid))
        self.db.commit()

    def signals_between(self, start: datetime, end: datetime, strategy: str | None = "ICT") -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM signals WHERE created_at >= ? AND created_at < ? AND (? IS NULL OR strategy=?) ORDER BY id",
            (iso(start), iso(end), strategy, strategy),
        ).fetchall()

    def all_signals(self, strategy: str | None = "ICT") -> list[sqlite3.Row]:
        return self.db.execute(
            "SELECT * FROM signals WHERE (? IS NULL OR strategy=?) ORDER BY id", (strategy, strategy)
        ).fetchall()

    # --- messages ---
    def queue(self, key: str, kind: str, text: str, now: datetime, photo: str | None = None,
              reply_key: str | None = None) -> bool:
        try:
            self.db.execute(
                "INSERT INTO messages (key, kind, text, photo, reply_key, status, created_at)"
                " VALUES (?,?,?,?,?, 'queued', ?)",
                (key, kind, text, photo, reply_key, iso(now)),
            )
            self.db.commit()
            return True
        except sqlite3.IntegrityError:
            return False  # already queued once: never twice

    def queued(self) -> list[sqlite3.Row]:
        return self.db.execute("SELECT * FROM messages WHERE status='queued' ORDER BY created_at, rowid").fetchall()

    def telegram_id(self, key: str | None) -> int | None:
        if key is None:
            return None
        r = self.db.execute("SELECT telegram_id FROM messages WHERE key=?", (key,)).fetchone()
        return r["telegram_id"] if r else None

    def set_message(self, key: str, status: str, telegram_id: int | None = None, error: str | None = None) -> None:
        self.db.execute(
            "UPDATE messages SET status=?, telegram_id=COALESCE(?, telegram_id), error=? WHERE key=?",
            (status, telegram_id, error, key),
        )
        self.db.commit()
