import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet

from app.settings import get_settings


@lru_cache(maxsize=1)
def _build_fernet() -> Fernet:
    settings = get_settings()
    raw = settings.token_enc_key.strip()
    if raw:
        if len(raw) == 44:
            key = raw.encode("utf-8")
        else:
            digest = hashlib.sha256(raw.encode("utf-8")).digest()
            key = base64.urlsafe_b64encode(digest)
    else:
        digest = hashlib.sha256(settings.app_secret_key.encode("utf-8")).digest()
        key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def encrypt_text(value: str) -> str:
    return _build_fernet().encrypt(value.encode("utf-8")).decode("utf-8")


def decrypt_text(value: str | None) -> str | None:
    if not value:
        return None
    return _build_fernet().decrypt(value.encode("utf-8")).decode("utf-8")
