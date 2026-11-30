"""SQLite database access.

SQLite is a single file on the server's disk, so there is no database port
open to the internet at all (one less thing to attack). Every query uses
"?" placeholders, never string formatting, which prevents SQL injection:
the values are sent separately from the SQL text, so they can never be
run as SQL.
"""

from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id            INTEGER PRIMARY KEY,
    username      TEXT    NOT NULL UNIQUE,
    password_hash TEXT    NOT NULL,
    created_at    REAL    NOT NULL DEFAULT (unixepoch('subsec'))
);

-- One row per photo. The photo itself is an encrypted file on disk; the
-- description is encrypted inside the row (BLOB).
CREATE TABLE IF NOT EXISTS captures (
    id              INTEGER PRIMARY KEY,
    device_id       TEXT    NOT NULL,
    created_at      REAL    NOT NULL,
    media_type      TEXT    NOT NULL CHECK (media_type IN ('image/jpeg', 'image/png')),
    image_file      TEXT    NOT NULL,
    description_enc BLOB,
    status          TEXT    NOT NULL
);

-- Sensor readings sent over pub-sub (distance, temperature, humidity).
CREATE TABLE IF NOT EXISTS readings (
    id          INTEGER PRIMARY KEY,
    device_id   TEXT    NOT NULL,
    kind        TEXT    NOT NULL CHECK (kind IN ('distance_mm', 'temperature_c', 'humidity_pct')),
    value       REAL    NOT NULL,
    created_at  REAL    NOT NULL
);
CREATE INDEX IF NOT EXISTS readings_by_time ON readings (device_id, kind, created_at);

-- Obstacle alerts worked out on the Pi.
CREATE TABLE IF NOT EXISTS alerts (
    id                   INTEGER PRIMARY KEY,
    device_id            TEXT    NOT NULL,
    level                TEXT    NOT NULL CHECK (level IN ('clear', 'caution', 'danger')),
    distance_mm          INTEGER,
    time_to_collision_s  REAL,
    created_at           REAL    NOT NULL
);
"""


class Database:
    def __init__(self, path: Path):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        # FastAPI may call us from several threads; one lock keeps writes in order.
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()
        try:
            path.chmod(0o600)  # only the server's own Linux user can read the file
        except OSError:
            pass  # Windows ignores Unix permissions

    @contextmanager
    def cursor(self) -> Iterator[sqlite3.Cursor]:
        with self._lock:
            cur = self._conn.cursor()
            try:
                yield cur
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            finally:
                cur.close()

    def close(self) -> None:
        self._conn.close()

    # ---------- users ----------

    def add_user(self, username: str, password_hash: str) -> None:
        with self.cursor() as cur:
            cur.execute("INSERT INTO users (username, password_hash) VALUES (?, ?)", (username, password_hash))

    def set_password(self, username: str, password_hash: str) -> bool:
        with self.cursor() as cur:
            cur.execute("UPDATE users SET password_hash = ? WHERE username = ?", (password_hash, username))
            return cur.rowcount == 1

    def get_password_hash(self, username: str) -> str | None:
        with self.cursor() as cur:
            row = cur.execute("SELECT password_hash FROM users WHERE username = ?", (username,)).fetchone()
        return row["password_hash"] if row else None

    def count_users(self) -> int:
        with self.cursor() as cur:
            return cur.execute("SELECT COUNT(*) FROM users").fetchone()[0]

    # ---------- captures ----------

    def add_capture(self, device_id: str, created_at: float, media_type: str, image_file: str, status: str) -> int:
        with self.cursor() as cur:
            cur.execute(
                "INSERT INTO captures (device_id, created_at, media_type, image_file, status) VALUES (?, ?, ?, ?, ?)",
                (device_id, created_at, media_type, image_file, status),
            )
            return cur.lastrowid

    def update_capture(self, capture_id: int, status: str, description_enc: bytes | None = None) -> None:
        with self.cursor() as cur:
            cur.execute(
                "UPDATE captures SET status = ?, description_enc = COALESCE(?, description_enc) WHERE id = ?",
                (status, description_enc, capture_id),
            )

    def get_capture(self, capture_id: int) -> sqlite3.Row | None:
        with self.cursor() as cur:
            return cur.execute("SELECT * FROM captures WHERE id = ?", (capture_id,)).fetchone()

    def latest_capture(self) -> sqlite3.Row | None:
        with self.cursor() as cur:
            return cur.execute("SELECT * FROM captures ORDER BY id DESC LIMIT 1").fetchone()

    def recent_captures(self, limit: int = 10) -> list[sqlite3.Row]:
        with self.cursor() as cur:
            return cur.execute("SELECT * FROM captures ORDER BY id DESC LIMIT ?", (limit,)).fetchall()

    # ---------- readings and alerts ----------

    def add_reading(self, device_id: str, kind: str, value: float, created_at: float) -> None:
        with self.cursor() as cur:
            cur.execute(
                "INSERT INTO readings (device_id, kind, value, created_at) VALUES (?, ?, ?, ?)",
                (device_id, kind, value, created_at),
            )

    def recent_readings(self, kind: str, limit: int = 60) -> list[sqlite3.Row]:
        with self.cursor() as cur:
            rows = cur.execute(
                "SELECT device_id, kind, value, created_at FROM readings WHERE kind = ? ORDER BY created_at DESC LIMIT ?",
                (kind, limit),
            ).fetchall()
        return list(reversed(rows))

    def add_alert(
        self, device_id: str, level: str, distance_mm: int | None, time_to_collision_s: float | None, created_at: float
    ) -> None:
        with self.cursor() as cur:
            cur.execute(
                "INSERT INTO alerts (device_id, level, distance_mm, time_to_collision_s, created_at) VALUES (?, ?, ?, ?, ?)",
                (device_id, level, distance_mm, time_to_collision_s, created_at),
            )

    def recent_alerts(self, limit: int = 20) -> list[sqlite3.Row]:
        with self.cursor() as cur:
            return cur.execute("SELECT * FROM alerts ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()
