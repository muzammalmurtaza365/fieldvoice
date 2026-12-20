"""Encryption for personal fields, and keyed hashes so they can still be looked up.

Keys come from the environment. FIELD_ENCRYPTION_KEYS lists Fernet keys, newest first; older
ones still decrypt, so keys can be rotated. Hashes carry a key version for the same reason.
"""

import hashlib
import hmac

from cryptography.fernet import Fernet, MultiFernet
from django.conf import settings


def _fernet() -> MultiFernet:
    return MultiFernet([Fernet(key) for key in settings.FIELD_ENCRYPTION_KEYS])


def encrypt(value: str) -> str:
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str) -> str:
    return _fernet().decrypt(token.encode()).decode()


def blind_index(purpose: str, value: str) -> str:
    """Same input, same output, but useless without the key. Used for lookups and opt-outs."""
    digest = hmac.new(
        settings.BLIND_INDEX_KEY.encode(), f"{purpose}:{value}".encode(), hashlib.sha256
    ).hexdigest()
    return f"v1:{digest}"
