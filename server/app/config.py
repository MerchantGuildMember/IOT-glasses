"""Server settings, read once from environment variables (or server/.env).

Why a separate module?
- Every secret is read in one place, so it is easy to check none are hardcoded.
- The app refuses to start with missing or weak secrets. A server that starts
  with an empty token would let anyone in, which is worse than not starting.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

SERVER_DIR = Path(__file__).resolve().parent.parent

# Secrets shorter than this are too easy to guess. 32 hex characters = 128 bits.
MIN_SECRET_LENGTH = 32

# Values copied straight from .env.example must never be used for real.
PLACEHOLDER_VALUES = {"", "change-me", "changeme", "password", "secret"}

VALID_LLM_BACKENDS = {"none", "local", "claude"}

# MQTT topics are built from the device id, so it must not contain / + or #
# (the MQTT wildcard characters) or it could reach other devices' topics.
DEVICE_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{1,32}")


class SettingsError(RuntimeError):
    """Raised when the configuration is missing or unsafe."""


@dataclass(frozen=True)
class Settings:
    session_secret: str
    device_token: str
    data_encryption_key: str
    database_path: Path
    data_dir: Path
    llm_backend: str = "claude"
    anthropic_api_key: str = field(default="", repr=False)
    claude_model: str = "claude-opus-5-5"
    https_only: bool = True
    max_image_bytes: int = 5 * 1024 * 1024
    login_max_attempts: int = 5
    login_lockout_seconds: int = 300
    # Photo upload limits, to protect the LLM credit (see CaptureRateLimiter).
    capture_min_interval_seconds: float = 1.0
    capture_daily_limit: int = 500
    # Which glasses this server looks after. Also its MQTT username, so the
    # broker's ACL can tie each device to its own topics.
    device_id: str = "glasses-01"
    # MQTT broker. Empty host = pub-sub turned off (used by tests).
    mqtt_host: str = ""
    mqtt_port: int = 8883
    mqtt_username: str = ""
    mqtt_password: str = field(default="", repr=False)
    mqtt_ca_file: str = ""
    mqtt_tls: bool = True

    def __repr__(self) -> str:  # never print secrets in logs or tracebacks
        return f"Settings(database_path={self.database_path}, llm_backend={self.llm_backend!r}, https_only={self.https_only})"


def _require_secret(env: dict[str, str], name: str) -> str:
    value = env.get(name, "").strip()
    if value.lower() in PLACEHOLDER_VALUES:
        raise SettingsError(f"{name} is not set. Copy server/.env.example to server/.env and fill it in.")
    if len(value) < MIN_SECRET_LENGTH:
        raise SettingsError(
            f"{name} is too short ({len(value)} characters, need {MIN_SECRET_LENGTH}+). "
            'Generate one with: python -c "import secrets; print(secrets.token_hex(32))"'
        )
    return value


def _bool(env: dict[str, str], name: str, default: bool) -> bool:
    raw = env.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _int(env: dict[str, str], name: str, default: int, minimum: int = 1) -> int:
    raw = env.get(name, "")
    if raw == "":
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise SettingsError(f"{name} must be a whole number, got {raw!r}") from exc
    if value < minimum:
        raise SettingsError(f"{name} must be at least {minimum}")
    return value


def _float(env: dict[str, str], name: str, default: float, minimum: float = 0.0) -> float:
    raw = env.get(name, "")
    if raw == "":
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise SettingsError(f"{name} must be a number, got {raw!r}") from exc
    if not value >= minimum:  # also rejects NaN
        raise SettingsError(f"{name} must be at least {minimum}")
    return value


def load_settings(env: dict[str, str] | None = None) -> Settings:
    """Build Settings from a dict (tests) or from the real environment + server/.env."""
    if env is None:
        load_dotenv(SERVER_DIR / ".env")
        env = dict(os.environ)

    llm_backend = env.get("LLM_BACKEND", "claude").strip().lower() or "claude"
    if llm_backend not in VALID_LLM_BACKENDS:
        raise SettingsError(f"LLM_BACKEND must be one of {sorted(VALID_LLM_BACKENDS)}, got {llm_backend!r}")

    data_dir = Path(env.get("DATA_DIR") or SERVER_DIR / "data")
    device_id = env.get("DEVICE_ID", "glasses-01").strip() or "glasses-01"
    if not DEVICE_ID_PATTERN.fullmatch(device_id):
        raise SettingsError("DEVICE_ID may only use letters, digits, - and _ (it becomes part of MQTT topics).")
    mqtt_host = env.get("MQTT_HOST", "").strip()

    return Settings(
        session_secret=_require_secret(env, "SESSION_SECRET"),
        device_token=_require_secret(env, "DEVICE_TOKEN"),
        data_encryption_key=_require_fernet_key(env),
        database_path=Path(env.get("DATABASE_PATH") or data_dir / "glasses.db"),
        data_dir=data_dir,
        llm_backend=llm_backend,
        anthropic_api_key=_require_anthropic_key(env) if llm_backend == "claude" else "",
        claude_model=env.get("CLAUDE_MODEL", "").strip() or "claude-opus-5-5",
        https_only=_bool(env, "HTTPS_ONLY", True),
        max_image_bytes=_int(env, "MAX_IMAGE_BYTES", 5 * 1024 * 1024),
        login_max_attempts=_int(env, "LOGIN_MAX_ATTEMPTS", 5),
        login_lockout_seconds=_int(env, "LOGIN_LOCKOUT_SECONDS", 300),
        capture_min_interval_seconds=_float(env, "CAPTURE_MIN_INTERVAL_SECONDS", 1.0),
        capture_daily_limit=_int(env, "CAPTURE_DAILY_LIMIT", 500),
        device_id=device_id,
        mqtt_host=mqtt_host,
        mqtt_port=_int(env, "MQTT_PORT", 8883),
        mqtt_username=env.get("MQTT_USERNAME", "").strip(),
        mqtt_password=_require_mqtt_password(env) if mqtt_host else "",
        mqtt_ca_file=env.get("MQTT_CA_FILE", "").strip(),
        mqtt_tls=_bool(env, "MQTT_TLS", True),
    )



def _require_fernet_key(env: dict[str, str]) -> str:
    from cryptography.fernet import Fernet

    key = env.get("DATA_ENCRYPTION_KEY", "").strip()
    if not key:
        raise SettingsError(
            "DATA_ENCRYPTION_KEY is not set. Generate one with: "
            'python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"'
        )
    try:
        Fernet(key.encode())
    except (ValueError, TypeError) as exc:
        raise SettingsError("DATA_ENCRYPTION_KEY is not a valid Fernet key (44 characters, URL-safe base64).") from exc
    return key


def _require_mqtt_password(env: dict[str, str]) -> str:
    if not env.get("MQTT_USERNAME", "").strip():
        raise SettingsError("MQTT_HOST is set, so MQTT_USERNAME must be set too (the broker refuses anonymous clients).")
    password = env.get("MQTT_PASSWORD", "")
    if password.lower() in PLACEHOLDER_VALUES or len(password) < 16:
        raise SettingsError("MQTT_PASSWORD must be set (16+ characters).")
    return password


def _require_anthropic_key(env: dict[str, str]) -> str:
    key = env.get("ANTHROPIC_API_KEY", "").strip()
    if key.lower() in PLACEHOLDER_VALUES:
        raise SettingsError(
            "LLM_BACKEND is claude, so ANTHROPIC_API_KEY must be set. "
            "Create a key at https://console.anthropic.com, or set LLM_BACKEND=local or none."
        )
    return key
