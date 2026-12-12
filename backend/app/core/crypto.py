"""Encryption of provider credentials at rest (ADR-0012)."""

import json
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken, MultiFernet

from app.core.config import get_settings


class CredentialDecryptionError(Exception):
    pass


@lru_cache
def _fernet() -> MultiFernet:
    keys = [k.strip() for k in get_settings().encryption_keys.split(",") if k.strip()]
    if not keys:
        raise RuntimeError("APP_ENCRYPTION_KEY is empty")
    return MultiFernet([Fernet(k.encode()) for k in keys])


def encrypt_secrets(secrets: dict[str, str]) -> bytes:
    return _fernet().encrypt(json.dumps(secrets, sort_keys=True).encode())


def decrypt_secrets(blob: bytes | None) -> dict[str, str]:
    if not blob:
        return {}
    try:
        return json.loads(_fernet().decrypt(bytes(blob)))
    except InvalidToken as exc:  # wrong/rotated-out key — surface, never guess
        raise CredentialDecryptionError("Stored credentials cannot be decrypted with the configured keys") from exc


def mask_secret(value: str) -> str:
    if len(value) <= 8:
        return "••••"
    return f"••••{value[-4:]}"
