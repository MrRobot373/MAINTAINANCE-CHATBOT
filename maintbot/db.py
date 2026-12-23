"""SQLite storage."""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

VERSION_1 = """
CREATE TABLE users (
    id INTEGER PRIMARY KEY,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    phone TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL CHECK (role IN ('worker', 'technician', 'engineer', 'admin')),
    password_hash TEXT NOT NULL,
    must_change_password INTEGER NOT NULL DEFAULT 1,
    active INTEGER NOT NULL DEFAULT 1,
    -- Raised to sign the user out everywhere.
    session_version INTEGER NOT NULL DEFAULT 1,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE vehicles (
    id INTEGER PRIMARY KEY,
    make TEXT NOT NULL,
    model TEXT NOT NULL,
    type TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '',
    image TEXT NOT NULL DEFAULT '',
    -- JSON: places on the image that open the faults of some systems.
    hotspots TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (make, model)
);
CREATE TABLE manuals (
    id INTEGER PRIMARY KEY,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles ON DELETE CASCADE,
    title TEXT NOT NULL,
    file TEXT NOT NULL,
    pages INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL DEFAULT 'processing' CHECK (status IN ('processing', 'ready', 'failed')),
    progress INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    note TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE TABLE chunks (
    id INTEGER PRIMARY KEY,
    manual_id INTEGER NOT NULL REFERENCES manuals ON DELETE CASCADE,
    page INTEGER NOT NULL,
    text TEXT NOT NULL,
    vector BLOB NOT NULL
);
CREATE INDEX chunks_manual ON chunks (manual_id);
CREATE TABLE faults (
    id INTEGER PRIMARY KEY,
    vehicle_id INTEGER NOT NULL REFERENCES vehicles ON DELETE CASCADE,
    system TEXT NOT NULL,
    part TEXT NOT NULL,
    issue TEXT NOT NULL DEFAULT '',
    symptom TEXT NOT NULL,
    clue TEXT NOT NULL DEFAULT '',
    inspection TEXT NOT NULL,
    action TEXT NOT NULL,
    vector BLOB NOT NULL
);
CREATE INDEX faults_vehicle ON faults (vehicle_id);
CREATE INDEX manuals_vehicle ON manuals (vehicle_id);
"""

VERSION_2 = """
CREATE TABLE api_keys (
    id INTEGER PRIMARY KEY,
    label TEXT NOT NULL,
    secret BLOB NOT NULL,
    hint TEXT NOT NULL,
    active INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX one_active_key ON api_keys (active) WHERE active;
CREATE TABLE settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE usage (day TEXT PRIMARY KEY, questions INTEGER NOT NULL, failed INTEGER NOT NULL);
-- Where to download the file from, for manuals that were not uploaded.
ALTER TABLE manuals ADD COLUMN url TEXT NOT NULL DEFAULT '';
ALTER TABLE manuals ADD COLUMN sha256 TEXT NOT NULL DEFAULT '';
"""
# Applied in order. Never edit a released entry: add a new one.
MIGRATIONS = (VERSION_1, VERSION_2)


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._path = path
        with self.connect() as db:
            db.execute("PRAGMA journal_mode = WAL")
            version = db.execute("PRAGMA user_version").fetchone()[0]
            self.is_new = version == 0
            for number, script in enumerate(MIGRATIONS[version:], version + 1):
                db.executescript(f"BEGIN; {script} PRAGMA user_version = {number}; COMMIT;")

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        """One transaction: committed on success, rolled back on error."""
        connection = sqlite3.connect(self._path, timeout=15)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def all(self, sql: str, *args) -> list[sqlite3.Row]:
        with self.connect() as db:
            return db.execute(sql, args).fetchall()

    def one(self, sql: str, *args) -> sqlite3.Row | None:
        with self.connect() as db:
            return db.execute(sql, args).fetchone()

    def run(self, sql: str, *args) -> int:
        """Execute one statement and return the new row's id."""
        with self.connect() as db:
            return db.execute(sql, args).lastrowid
