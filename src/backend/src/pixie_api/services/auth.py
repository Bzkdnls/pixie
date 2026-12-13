import hashlib
import secrets
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

_HASHER = PasswordHasher()
ALGORITHM = "HS256"
Clock = Callable[[], datetime]
# nem létező felhasználónál is fut hash-ellenőrzés (időzítéses felhasználónév-felderítés ellen)
DUMMY_HASH = _HASHER.hash("dummy-password-for-timing")


def now_utc() -> datetime:
    return datetime.now(UTC)


def hash_password(password: str) -> str:
    return _HASHER.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _HASHER.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def create_access_token(user_id: int, secret: str, ttl_s: int = 900, clock: Clock = now_utc) -> str:
    now = clock()
    claims = {
        "sub": str(user_id),
        "jti": uuid.uuid4().hex,
        "iat": now,
        "exp": now + timedelta(seconds=ttl_s),
    }
    return jwt.encode(claims, secret, algorithm=ALGORITHM)


class InvalidTokenError(Exception):
    pass


def decode_access_token(token: str, secret: str, clock: Clock = now_utc) -> int:
    """A token alanyának (felhasználó) azonosítója; lejárt / hamis tokenre kivétel."""
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[ALGORITHM],
            options={"verify_exp": False, "require": ["sub", "exp", "jti"]},
        )
        exp = datetime.fromtimestamp(float(claims["exp"]), tz=UTC)
        sub = int(claims["sub"])
    except (jwt.PyJWTError, ValueError, TypeError, OverflowError) as exc:
        raise InvalidTokenError from exc
    if exp <= clock():
        msg = "expired"
        raise InvalidTokenError(msg)
    return sub


def new_refresh_token() -> tuple[str, str]:
    raw = secrets.token_urlsafe(48)
    return raw, hash_refresh(raw)


def hash_refresh(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()
