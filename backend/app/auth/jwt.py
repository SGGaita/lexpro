from datetime import datetime, timedelta, timezone
from typing import Optional

import jwt
from jwt import PyJWTError
from passlib.context import CryptContext

from app.config import settings

pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

# Used to keep login timing similar whether or not the email exists.
_DUMMY_HASH = pwd_context.hash("lexpro-timing-equaliser")


def verify_password(plain: str, hashed: str) -> bool:
    return pwd_context.verify(plain, hashed)


def burn_password_check(plain: str) -> None:
    pwd_context.verify(plain, _DUMMY_HASH)


def hash_password(password: str) -> str:
    return pwd_context.hash(password)


def _encode(claims: dict, lifetime: timedelta) -> str:
    now = datetime.now(timezone.utc)
    payload = {**claims, "iat": now, "exp": now + lifetime}
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.ALGORITHM)


def create_access_token(data: dict, expires_delta: Optional[timedelta] = None) -> str:
    """Short-lived session token. Always carries typ=access."""
    lifetime = expires_delta or timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return _encode({**data, "typ": "access"}, lifetime)


def create_mfa_challenge_token(user_id: str, tenant_id: str) -> str:
    """Proves the password step passed; only good for /auth/mfa/verify for 5 minutes."""
    return _encode({"sub": user_id, "tid": tenant_id, "typ": "mfa"}, timedelta(minutes=5))


def decode_token(token: str, expected_type: str = "access") -> Optional[dict]:
    try:
        payload = jwt.decode(token, settings.SECRET_KEY, algorithms=[settings.ALGORITHM])
    except PyJWTError:
        return None
    if payload.get("typ") != expected_type:
        return None
    return payload
