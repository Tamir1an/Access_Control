"""Shared demo database. Foreign keys mirror the diagram in the web interface."""
import sqlite3
import time
from datetime import datetime, timezone
from common import DATA

DB = DATA / "system.db"


def now() -> str:
    return datetime.now(timezone.utc).isoformat()


def connect() -> sqlite3.Connection:
    db = sqlite3.connect(DB, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    db.execute("PRAGMA busy_timeout=10000")
    return db


SCHEMA = """
        CREATE TABLE IF NOT EXISTS people (
            id TEXT PRIMARY KEY,
            full_name TEXT NOT NULL,
            role TEXT NOT NULL,
            allowed INTEGER NOT NULL CHECK(allowed IN (0, 1)),
            photo BLOB NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS face_templates (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            person_id TEXT NOT NULL REFERENCES people(id) ON DELETE CASCADE,
            embedding BLOB NOT NULL,
            model TEXT NOT NULL,
            created_at TEXT NOT NULL,
            UNIQUE(person_id, model)
        );
        CREATE INDEX IF NOT EXISTS face_templates_person_idx ON face_templates(person_id);
        CREATE TABLE IF NOT EXISTS demo_seed_suppressed (
            person_id TEXT PRIMARY KEY
        );
        CREATE TABLE IF NOT EXISTS passage_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            timestamp TEXT NOT NULL,
            camera_id TEXT NOT NULL,
            person_id TEXT REFERENCES people(id) ON DELETE SET NULL,
            similarity_percent REAL NOT NULL,
            recognition_result TEXT NOT NULL,
            access TEXT NOT NULL,
            reason TEXT NOT NULL,
            turnstile_state TEXT NOT NULL,
            elapsed_ms REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS passage_events_time_idx ON passage_events(timestamp);
"""


def ensure_schema() -> None:
    # Several services can start against the same new SQLite file at once.
    for attempt in range(40):
        try:
            with connect() as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.executescript(SCHEMA)
            return
        except sqlite3.OperationalError as exc:
            if "locked" not in str(exc).lower() or attempt == 39:
                raise
            time.sleep(0.1)
