"""Encryption at rest for photos and LLM descriptions.

Uses Fernet from the `cryptography` package: AES-128 in CBC mode plus an
HMAC-SHA256 tag. Encryption hides the data; the HMAC tag means any change
to the stored bytes is detected and decryption fails instead of returning
tampered data.

The key lives only in the server's .env (DATA_ENCRYPTION_KEY), never in the
database or the repo. Someone who copies the database or the data folder
without the key sees only random-looking bytes.

Generate a key with:
    python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken


class DecryptionError(Exception):
    """The data was changed, or it was encrypted with a different key."""


class Encryptor:
    def __init__(self, key: str):
        try:
            self._fernet = Fernet(key.encode())
        except (ValueError, TypeError) as exc:
            raise ValueError("DATA_ENCRYPTION_KEY is not a valid Fernet key") from exc

    def encrypt(self, data: bytes) -> bytes:
        return self._fernet.encrypt(data)

    def decrypt(self, token: bytes) -> bytes:
        try:
            return self._fernet.decrypt(token)
        except InvalidToken as exc:
            raise DecryptionError("Could not decrypt: wrong key or tampered data") from exc

    def encrypt_text(self, text: str) -> bytes:
        return self.encrypt(text.encode("utf-8"))

    def decrypt_text(self, token: bytes) -> str:
        return self.decrypt(token).decode("utf-8")
