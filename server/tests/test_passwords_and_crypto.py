import pytest
from cryptography.fernet import Fernet

from app.crypto import DecryptionError, Encryptor
from app.passwords import hash_password, verify_password


def test_hash_is_not_the_password():
    stored = hash_password("correct horse battery")
    assert "correct horse battery" not in stored
    assert stored.startswith("scrypt$")


def test_right_password_verifies_and_wrong_does_not():
    stored = hash_password("correct horse battery")
    assert verify_password("correct horse battery", stored)
    assert not verify_password("correct horse batterY", stored)


def test_same_password_gets_different_hashes():
    # Different random salt each time.
    assert hash_password("correct horse battery") != hash_password("correct horse battery")


def test_short_password_is_refused():
    with pytest.raises(ValueError):
        hash_password("short")


@pytest.mark.parametrize("garbage", ["", "plain", "md5$abc", "scrypt$x$y$z$00$00"])
def test_garbage_hash_never_verifies(garbage):
    assert not verify_password("anything at all", garbage)


def test_encrypt_round_trip():
    enc = Encryptor(Fernet.generate_key().decode())
    token = enc.encrypt_text("A door is ahead")
    assert b"door" not in token
    assert enc.decrypt_text(token) == "A door is ahead"


def test_wrong_key_cannot_decrypt():
    token = Encryptor(Fernet.generate_key().decode()).encrypt(b"secret photo")
    with pytest.raises(DecryptionError):
        Encryptor(Fernet.generate_key().decode()).decrypt(token)


def test_tampered_data_is_detected():
    enc = Encryptor(Fernet.generate_key().decode())
    token = bytearray(enc.encrypt(b"secret photo"))
    token[-5] ^= 1  # flip one bit
    with pytest.raises(DecryptionError):
        enc.decrypt(bytes(token))
