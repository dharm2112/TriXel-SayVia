import secrets
from functools import lru_cache

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError

_PASSWORD_HASHER = PasswordHasher(type=Type.ID)


@lru_cache(maxsize=1)
def _dummy_hash() -> str:
    return _PASSWORD_HASHER.hash(secrets.token_urlsafe(32))


def hash_password(password: str) -> str:
    """Hash a plain-text password using Argon2id."""
    return _PASSWORD_HASHER.hash(password)


def verify_password(password_hash: str | None, password: str) -> bool:
    """Verify a password against an Argon2id hash in constant-work fashion."""
    if not password_hash or not password:
        try:
            _PASSWORD_HASHER.verify(_dummy_hash(), password or "invalid")
        except (VerifyMismatchError, VerificationError, InvalidHashError):
            pass
        return False
    try:
        return bool(_PASSWORD_HASHER.verify(password_hash, password))
    except (VerifyMismatchError, VerificationError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """Return True if an existing Argon2id hash should be upgraded on next login."""
    return _PASSWORD_HASHER.check_needs_rehash(password_hash)


def validate_password_strength(password: str) -> str:
    """Validate minimum password strength without logging or echoing secrets."""
    if len(password) < 12 or len(password) > 128:
        raise ValueError("Password must be between 12 and 128 characters.")
    if password.strip() != password and not password.strip():
        raise ValueError("Password cannot be blank.")
    has_letter = any(ch.isalpha() for ch in password)
    has_digit_or_symbol = any(not ch.isalpha() for ch in password)
    if not (has_letter and has_digit_or_symbol):
        raise ValueError("Password must include both letters and numbers or symbols.")
    return password
