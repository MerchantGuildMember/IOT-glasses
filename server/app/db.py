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
