"""Password hashing with scrypt (built into Python, no extra package).

We never store a password. We store a *hash*: a one-way scramble of
(salt + password). At login we hash what the user typed with the same salt
and compare. If the database leaks, the attacker only gets hashes.

- salt: 16 random bytes per user, so two users with the same password get
  different hashes and pre-computed "rainbow tables" are useless.
- scrypt is deliberately slow and memory-hungry, so guessing billions of
  passwords on a graphics card is expensive.

Stored format:  scrypt$<n>$<r>$<p>$<salt hex>$<hash hex>
"""

from __future__ import annotations

import hashlib
import hmac
import os

# scrypt cost settings (n = CPU/memory cost, r = block size, p = parallelism).
# n=2**14, r=8 uses ~16 MB of RAM per hash, which is fine on a small EC2 box.
N, R, P = 2**14, 8, 1
SALT_BYTES = 16
KEY_BYTES = 32
MIN_PASSWORD_LENGTH = 12


def hash_password(password: str) -> str:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters")
    salt = os.urandom(SALT_BYTES)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=N, r=R, p=P, dklen=KEY_BYTES)
    return f"scrypt${N}${R}${P}${salt.hex()}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt_hex, digest_hex = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = bytes.fromhex(digest_hex)
        actual = hashlib.scrypt(
            password.encode(), salt=bytes.fromhex(salt_hex), n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
    except (ValueError, TypeError):
        return False
    # compare_digest takes the same time whether the first or last byte differs,
    # so an attacker cannot learn the hash byte by byte from response times.
    return hmac.compare_digest(actual, expected)


# A real hash of a random password. Used when the username does not exist, so a
# login for an unknown user takes as long as one for a real user (no timing hint
# about which usernames exist).
DUMMY_HASH = hash_password(os.urandom(16).hex())
