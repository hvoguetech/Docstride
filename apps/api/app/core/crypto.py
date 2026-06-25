"""Symmetric encryption for secrets stored at rest (e.g. a workspace's S3 secret key).

Uses Fernet with a key derived from settings.SECRET_KEY, so no new key material to manage.
SECRET_KEY must be stable in production (it already is — it signs JWTs); if it ever changes,
previously-encrypted values become undecryptable (decrypt_secret then returns None).
"""

import base64
import hashlib
from typing import Optional

from cryptography.fernet import Fernet, InvalidToken

from .config import settings


def _fernet() -> Fernet:
    # Fernet needs a 32-byte urlsafe-base64 key; derive one deterministically from SECRET_KEY.
    key = base64.urlsafe_b64encode(hashlib.sha256(settings.SECRET_KEY.encode()).digest())
    return Fernet(key)


def encrypt_secret(plaintext: Optional[str]) -> Optional[str]:
    """Encrypt a secret for storage. Returns None for empty input."""
    if not plaintext:
        return None
    return _fernet().encrypt(plaintext.encode()).decode()


def decrypt_secret(token: Optional[str]) -> Optional[str]:
    """Decrypt a stored secret. Returns None if missing or undecryptable."""
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode()).decode()
    except (InvalidToken, ValueError, TypeError):
        return None
