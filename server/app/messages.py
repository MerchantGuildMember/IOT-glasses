"""The MQTT topics and the shape of every message on them.

Topic layout (one set per device, e.g. device id "glasses-01"):

    glasses/<id>/readings   Pi -> server   sensor readings (JSON)
    glasses/<id>/alerts     Pi -> server   obstacle alert level changes (JSON)
    glasses/<id>/status     Pi -> server   "online" / "offline" (retained, last will)
    glasses/<id>/commands   server -> Pi   "say" text or "capture" a photo (JSON)

Every incoming message is checked with a pydantic model before it is used.
Anything malformed, too big or with extra fields is dropped, so a bad or
hostile message cannot put junk in the database.
"""

from __future__ import annotations

import time
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

TOPIC_ROOT = "glasses"
MAX_PAYLOAD_BYTES = 2048


def topic(device_id: str, channel: str) -> str:
    return f"{TOPIC_ROOT}/{device_id}/{channel}"


def parse_topic(value: str) -> tuple[str, str] | None:
    parts = value.split("/")
    if len(parts) != 3 or parts[0] != TOPIC_ROOT:
        return None
    return parts[1], parts[2]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _not_in_future(ts: float) -> float:
    if ts > time.time() + 300:
        raise ValueError("timestamp is in the future")
    return ts


class Reading(_Strict):
    ts: float = Field(gt=1_600_000_000)
    distance_mm: int | None = Field(default=None, ge=0, le=8191)
    temperature_c: float | None = Field(default=None, ge=-40, le=80)  # DHT22 rated range
    humidity_pct: float | None = Field(default=None, ge=0, le=100)

    _ts = field_validator("ts")(_not_in_future)


class Alert(_Strict):
    ts: float = Field(gt=1_600_000_000)
    level: Literal["clear", "caution", "danger"]
    distance_mm: int | None = Field(default=None, ge=0, le=8191)
    time_to_collision_s: float | None = Field(default=None, ge=0, le=60)

    _ts = field_validator("ts")(_not_in_future)


class SayCommand(_Strict):
    type: Literal["say"]
    text: str = Field(min_length=1, max_length=300)


class CaptureCommand(_Strict):
    type: Literal["capture"]


def decode(model: type[BaseModel], payload: bytes) -> BaseModel | None:
    """Validate one MQTT payload. Returns None (and the caller drops it) if it is bad."""
    if len(payload) > MAX_PAYLOAD_BYTES:
        return None
    try:
        return model.model_validate_json(payload)
    except ValidationError:
        return None
