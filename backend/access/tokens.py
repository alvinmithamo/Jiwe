import hashlib
import secrets

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings
from django.core.exceptions import ImproperlyConfigured


class AccessTokenError(Exception):
    pass


def _fernet() -> Fernet:
    key = settings.ACCESS_LINK_ENCRYPTION_KEY
    if not key:
        raise ImproperlyConfigured(
            "ACCESS_LINK_ENCRYPTION_KEY must be configured before granting access."
        )
    try:
        return Fernet(key.encode("ascii"))
    except (ValueError, UnicodeEncodeError) as exc:
        raise ImproperlyConfigured(
            "ACCESS_LINK_ENCRYPTION_KEY must be a valid Fernet key."
        ) from exc


def validate_access_token_encryption() -> None:
    _fernet()


def create_access_token() -> tuple[str, str, str]:
    token = secrets.token_urlsafe(24)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    encrypted_token = _fernet().encrypt(token.encode("ascii")).decode("ascii")
    return token, token_hash, encrypted_token


def decrypt_access_token(encrypted_token: str) -> str:
    try:
        return _fernet().decrypt(encrypted_token.encode("ascii")).decode("ascii")
    except (InvalidToken, UnicodeDecodeError, UnicodeEncodeError) as exc:
        raise AccessTokenError("Could not decrypt the access-link token.") from exc
