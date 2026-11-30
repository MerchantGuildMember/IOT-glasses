"""Pi settings, read from pi/.env. Secrets never live in the code."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

PI_DIR = Path(__file__).resolve().parent.parent
DEVICE_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,32}")


class ConfigError(RuntimeError):
    pass


@dataclass(frozen=True)
class PiSettings:
    server_url: str
    device_token: str = field(repr=False)
    device_id: str = "glasses-01"
    mqtt_host: str = ""
    mqtt_port: int = 8883
    mqtt_password: str = field(default="", repr=False)
    mqtt_ca_file: str = ""
    mqtt_tls: bool = True
    alert_mm: int = 500
    caution_mm: int = 1000
    reading_interval_s: float = 1.0
    climate_interval_s: float = 10.0

    @property
    def mqtt_username(self) -> str:
        # The Pi logs in to the broker as its device id; the broker's ACL
        # pattern glasses/%u/... then limits it to its own topics.
        return self.device_id


def _flag(env: dict[str, str], name: str, default: bool) -> bool:
    raw = env.get(name, "")
    return default if raw == "" else raw.strip().lower() in {"1", "true", "yes", "on"}


def load_pi_settings(env: dict[str, str] | None = None) -> PiSettings:
    if env is None:
        load_dotenv(PI_DIR / ".env")
        env = dict(os.environ)

    server_url = env.get("SERVER_URL", "").strip().rstrip("/")
    if not server_url:
        raise ConfigError("SERVER_URL is not set. Copy pi/.env.example to pi/.env and fill it in.")
    # Photos must travel encrypted. Plain http is only allowed for testing on
    # your own Wi-Fi, and only if you say so explicitly.
    if not server_url.startswith("https://") and not _flag(env, "ALLOW_INSECURE_HTTP", False):
        raise ConfigError("SERVER_URL must start with https:// (set ALLOW_INSECURE_HTTP=1 only for home testing).")

    token = env.get("DEVICE_TOKEN", "").strip()
    if len(token) < 32:
        raise ConfigError("DEVICE_TOKEN is missing or too short. It must match DEVICE_TOKEN in server/.env.")

    device_id = env.get("DEVICE_ID", "glasses-01").strip() or "glasses-01"
    if not DEVICE_ID_PATTERN.fullmatch(device_id):
        raise ConfigError("DEVICE_ID may only use letters, digits, - and _.")

    mqtt_host = env.get("MQTT_HOST", "").strip()
    mqtt_password = env.get("MQTT_PASSWORD", "")
    if mqtt_host and len(mqtt_password) < 16:
        raise ConfigError("MQTT_HOST is set, so MQTT_PASSWORD (16+ characters) must be set too.")

    try:
        mqtt_port = int(env.get("MQTT_PORT", "8883") or 8883)
        alert_mm = int(env.get("ALERT_MM", "500") or 500)
        caution_mm = int(env.get("CAUTION_MM", "1000") or 1000)
    except ValueError as exc:
        raise ConfigError(f"Number setting is not a whole number: {exc}") from exc
    if not 0 < alert_mm < caution_mm <= 2000:
        raise ConfigError("Need 0 < ALERT_MM < CAUTION_MM <= 2000.")

    return PiSettings(
        server_url=server_url,
        device_token=token,
        device_id=device_id,
        mqtt_host=mqtt_host,
        mqtt_port=mqtt_port,
        mqtt_password=mqtt_password,
        mqtt_ca_file=env.get("MQTT_CA_FILE", "").strip(),
        mqtt_tls=_flag(env, "MQTT_TLS", True),
        alert_mm=alert_mm,
        caution_mm=caution_mm,
    )
