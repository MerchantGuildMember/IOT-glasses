"""Server settings, read once from environment variables (or server/.env).

Why a separate module?
- Every secret is read in one place, so it is easy to check none are hardcoded.
- The app refuses to start with missing or weak secrets. A server that starts
  with an empty token would let anyone in, which is worse than not starting.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

SERVER_DIR = Path(__file__).resolve().parent.parent

# Secrets shorter than this are too easy to guess. 32 hex characters = 128 bits.
MIN_SECRET_LENGTH = 32

# Values copied straight from .env.example must never be used for real.
PLACEHOLDER_VALUES = {"", "change-me", "changeme", "password", "secret"}

VALID_LLM_BACKENDS = {"none", "local", "claude"}


class SettingsError(RuntimeError):
    """Raised when the configuration is missing or unsafe."""


@dataclass(frozen=True)
class Settings:
    session_secret: str
    device_token: str
    data_encryption_key: str
    database_path: Path
    data_dir: Path
    llm_backend: str = "none"
    https_only: bool = False
    max_image_bytes: int = 5 * 1024 * 1024
    login_max_attempts: int = 5
    login_lockout_seconds: int = 300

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


def load_settings(env: dict[str, str] | None = None) -> Settings:
    """Build Settings from a dict (tests) or from the real environment + server/.env."""
    if env is None:
        load_dotenv(SERVER_DIR / ".env")
        env = dict(os.environ)

    llm_backend = env.get("LLM_BACKEND", "none").strip().lower() or "none"
    if llm_backend not in VALID_LLM_BACKENDS:
        raise SettingsError(f"LLM_BACKEND must be one of {sorted(VALID_LLM_BACKENDS)}, got {llm_backend!r}")

    data_dir = Path(env.get("DATA_DIR") or SERVER_DIR / "data")

    return Settings(
        session_secret=_require_secret(env, "SESSION_SECRET"),
        device_token=_require_secret(env, "DEVICE_TOKEN"),
        data_encryption_key=_require_fernet_key(env),
        database_path=Path(env.get("DATABASE_PATH") or data_dir / "glasses.db"),
        data_dir=data_dir,
        llm_backend=llm_backend,
        https_only=_bool(env, "HTTPS_ONLY", False),
        max_image_bytes=_int(env, "MAX_IMAGE_BYTES", 5 * 1024 * 1024),
        login_max_attempts=_int(env, "LOGIN_MAX_ATTEMPTS", 5),
        login_lockout_seconds=_int(env, "LOGIN_LOCKOUT_SECONDS", 300),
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
