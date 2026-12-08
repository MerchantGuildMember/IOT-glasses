"""Shared test setup: a fresh app with throwaway secrets and a temp folder.

No real .env, no network, no LLM, no hardware.
"""

import re

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.config import load_settings
from app.main import create_app
from app.passwords import hash_password

DEVICE_TOKEN = "d" * 64
USERNAME = "carer"
PASSWORD = "correct horse battery"

# Smallest valid-looking files: the right "magic bytes" plus some padding.
JPEG_BYTES = b"\xff\xd8\xff\xe0" + b"\x00" * 100
PNG_BYTES = b"\x89PNG\r\n\x1a\n" + b"\x00" * 100


@pytest.fixture
def env(tmp_path):
    return {
        "SESSION_SECRET": "s" * 64,
        "DEVICE_TOKEN": DEVICE_TOKEN,
        "DATA_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "DATA_DIR": str(tmp_path / "data"),
        "LLM_BACKEND": "none",
        # Most tests upload several photos in a row; the rate-limit tests
        # in test_capture.py turn the 1-per-second rule back on.
        "CAPTURE_MIN_INTERVAL_SECONDS": "0",
        # The test client talks plain http://testserver, so secure-only cookies would never come back.
        "HTTPS_ONLY": "0",
    }


@pytest.fixture
def app(env):
    application = create_app(load_settings(env))
    application.state.db.add_user(USERNAME, hash_password(PASSWORD))
    yield application
    application.state.db.close()


@pytest.fixture
def client(app):
    return TestClient(app)


def csrf_from(html: str) -> str:
    match = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert match, "page has no CSRF token"
    return match.group(1)


def login(client, username=USERNAME, password=PASSWORD):
    token = csrf_from(client.get("/login").text)
    return client.post(
        "/login",
        data={"username": username, "password": password, "csrf_token": token},
        follow_redirects=False,
    )


@pytest.fixture
def logged_in(client):
    assert login(client).status_code == 303
    return client


def upload(client, data=JPEG_BYTES, content_type="image/jpeg", token=DEVICE_TOKEN):
    return client.post(
        "/api/capture",
        headers={"X-Device-Token": token},
        files={"image": ("photo.jpg", data, content_type)},
    )
