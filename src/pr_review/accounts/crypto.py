"""Password hashing (Argon2id) and token encryption (AES-256-GCM)."""

from __future__ import annotations

import base64
import binascii
import os

from cryptography.exceptions import InvalidKey, InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.argon2 import Argon2id


def hash_password(password: str) -> str:
    # OWASP's recommended minimum: 19 MiB of memory, two passes, one lane.
    kdf = Argon2id(salt=os.urandom(16), length=32, iterations=2, lanes=1, memory_cost=19 * 1024)
    return kdf.derive_phc_encoded(password.encode())


def verify_password(password: str, encoded: str) -> bool:
    try:
        Argon2id.verify_phc_encoded(password.encode(), encoded)
    except InvalidKey:
        return False
    return True


def new_vault_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(32)).decode()


class VaultCipher:
    """The key lives in the environment and the ciphertext in the database, so a stolen database
    alone reveals no tokens."""

    def __init__(self, key: str) -> None:
        try:
            raw = base64.urlsafe_b64decode(key)
        except (binascii.Error, ValueError):
            raw = b""
        if len(raw) != 32:
            raise RuntimeError("VAULT_KEY is not valid. Create one with: pr-review init")
        self._aead = AESGCM(raw)

    def encrypt(self, secret: str, *, owner: str) -> bytes:
        nonce = os.urandom(12)
        # The owner is authenticated too, so a row copied to another user does not decrypt.
        return nonce + self._aead.encrypt(nonce, secret.encode(), owner.encode())

    def decrypt(self, blob: bytes, *, owner: str) -> str | None:
        """Return None if the key has changed or the data was tampered with."""
        try:
            return self._aead.decrypt(blob[:12], blob[12:], owner.encode()).decode()
        except InvalidTag:
            return None
