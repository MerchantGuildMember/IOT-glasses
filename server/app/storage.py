"""Saving and loading captures (photo + description), encrypted at rest."""

from __future__ import annotations

import os
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .crypto import Encryptor
from .db import Database


@dataclass
class Capture:
    id: int
    device_id: str
    created_at: float
    media_type: str
    status: str
    description: str


class CaptureStore:
    def __init__(self, db: Database, encryptor: Encryptor, data_dir: Path):
        self.db = db
        self.encryptor = encryptor
        self.image_dir = data_dir / "captures"
        self.image_dir.mkdir(parents=True, exist_ok=True)

    def save(self, device_id: str, image_bytes: bytes, media_type: str, status: str) -> int:
        # A random file name, not one from the upload, so a crafted name like
        # "../../etc/passwd" can never choose where the file goes (path traversal).
        file_name = f"{uuid.uuid4().hex}.enc"
        path = self.image_dir / file_name
        path.write_bytes(self.encryptor.encrypt(image_bytes))
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
        return self.db.add_capture(device_id, time.time(), media_type, file_name, status)

    def set_result(self, capture_id: int, status: str, description: str | None = None) -> None:
        encrypted = self.encryptor.encrypt_text(description) if description is not None else None
        self.db.update_capture(capture_id, status, encrypted)

    def _to_capture(self, row) -> Capture:
        description = self.encryptor.decrypt_text(row["description_enc"]) if row["description_enc"] else ""
        return Capture(row["id"], row["device_id"], row["created_at"], row["media_type"], row["status"], description)

    def get(self, capture_id: int) -> Capture | None:
        row = self.db.get_capture(capture_id)
        return self._to_capture(row) if row else None

    def latest(self) -> Capture | None:
        row = self.db.latest_capture()
        return self._to_capture(row) if row else None

    def recent(self, limit: int = 10) -> list[Capture]:
        return [self._to_capture(row) for row in self.db.recent_captures(limit)]

    def load_image(self, capture_id: int) -> tuple[bytes, str] | None:
        row = self.db.get_capture(capture_id)
        if row is None:
            return None
        path = self.image_dir / row["image_file"]
        if not path.exists():
            return None
        return self.encryptor.decrypt(path.read_bytes()), row["media_type"]
