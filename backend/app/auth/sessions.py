"""Cookie-based sessions with rotating refresh tokens.

* Access token: 15-minute JWT in an httpOnly cookie scoped to ``/api``.
* Refresh token: random 256-bit value in an httpOnly cookie scoped to ``/api/v1/auth``;
  only its SHA-256 hash is stored. Every refresh revokes the old token and issues a new
  one in the same *family*. Presenting a token that was already rotated (outside a short
  grace period for concurrent tabs) is treated as theft and revokes the whole family.
* Nothing the browser's JavaScript can read ever contains a credential.
"""
import hashlib
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional

from fastapi import HTTPException, Request, Response, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.jwt import create_access_token
from app.config import settings
from app.models import RefreshToken, User, UserMFA

ACCESS_COOKIE_PATH = "/api"
AUTH_COOKIE_PATH = "/api/v1/auth"
MFA_COOKIE_NAME = "lexpro_mfa"
ROTATION_GRACE = timedelta(seconds=20)


def utcnow() -> datetime:
    """Naive UTC, matching the DateTime columns used across the schema."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def client_ip(request: Request) -> str:
    real = request.headers.get("x-real-ip")
    if real:
        return real.strip()[:64]
    fwd = request.headers.get("x-forwarded-for")
    if fwd:
        return fwd.split(",")[0].strip()[:64]
    return (request.client.host if request.client else "unknown")[:64]


def require_csrf_header(request: Request) -> None:
    """Custom header check: a cross-site form or image can't add headers, and a cross-site
    fetch that adds one needs a CORS preflight, which only allowed origins pass."""
    if request.method in SAFE_METHODS:
        return
    if request.headers.get(settings.CSRF_HEADER_NAME) != "1":
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Missing CSRF header")


def _set_cookie(response: Response, name: str, value: str, max_age: int, path: str) -> None:
    response.set_cookie(
        key=name, value=value, max_age=max_age, path=path,
        httponly=True, secure=settings.cookie_secure, samesite="lax",
    )


def clear_session_cookies(response: Response) -> None:
    for name, path in (
        (settings.ACCESS_COOKIE_NAME, ACCESS_COOKIE_PATH),
        (settings.REFRESH_COOKIE_NAME, AUTH_COOKIE_PATH),
        (MFA_COOKIE_NAME, AUTH_COOKIE_PATH),
    ):
        response.delete_cookie(name, path=path, secure=settings.cookie_secure, httponly=True, samesite="lax")


def set_mfa_challenge_cookie(response: Response, token: str) -> None:
    _set_cookie(response, MFA_COOKIE_NAME, token, 300, AUTH_COOKIE_PATH)


async def mfa_enabled(db: AsyncSession, user_id: str) -> bool:
    row = await db.get(UserMFA, user_id)
    return bool(row and row.enabled_at)


async def mfa_setup_required(db: AsyncSession, user: User) -> bool:
    return user.role.value in settings.mfa_required_roles and not await mfa_enabled(db, user.id)


async def issue_session(
    response: Response,
    db: AsyncSession,
    user: User,
    request: Request,
    *,
    mfa_verified: bool,
    family_id: Optional[str] = None,
) -> dict:
    """Create a refresh token row, set both cookies, and return session flags."""
    setup_required = await mfa_setup_required(db, user)
    family_id = family_id or str(uuid.uuid4())
    raw_refresh = secrets.token_urlsafe(32)
    db.add(RefreshToken(
        user_id=user.id,
        tenant_id=user.tenant_id,
        family_id=family_id,
        token_hash=_hash(raw_refresh),
        mfa_verified=mfa_verified,
        expires_at=utcnow() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
        user_agent=(request.headers.get("user-agent") or "")[:300],
        ip_address=client_ip(request),
    ))
    await db.commit()

    access = create_access_token({
        "sub": user.id,
        "tid": user.tenant_id,
        "sid": family_id,
        "mfa": mfa_verified,
        "setup": setup_required,
    })
    _set_cookie(response, settings.ACCESS_COOKIE_NAME, access,
                settings.ACCESS_TOKEN_EXPIRE_MINUTES * 60, ACCESS_COOKIE_PATH)
    _set_cookie(response, settings.REFRESH_COOKIE_NAME, raw_refresh,
                settings.REFRESH_TOKEN_EXPIRE_DAYS * 86400, AUTH_COOKIE_PATH)
    response.delete_cookie(MFA_COOKIE_NAME, path=AUTH_COOKIE_PATH)
    return {"mfa_setup_required": setup_required, "session_id": family_id}


async def revoke_family(db: AsyncSession, family_id: str) -> None:
    await db.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )
    await db.commit()


async def revoke_user_sessions(db: AsyncSession, user_id: str, *, except_family: Optional[str] = None) -> None:
    q = update(RefreshToken).where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None))
    if except_family:
        q = q.where(RefreshToken.family_id != except_family)
    await db.execute(q.values(revoked_at=utcnow()))
    await db.commit()


async def rotate_refresh_token(db: AsyncSession, raw_token: Optional[str]) -> Optional[RefreshToken]:
    """Validate and revoke a presented refresh token. Returns the old row if a new token may be issued."""
    if not raw_token:
        return None
    row = (await db.execute(
        select(RefreshToken).where(RefreshToken.token_hash == _hash(raw_token))
    )).scalar_one_or_none()
    if row is None:
        return None
    now = utcnow()
    if row.revoked_at is not None:
        if now - row.revoked_at <= ROTATION_GRACE:
            # Two tabs refreshed at once: allow it if the family wasn't logged out meanwhile.
            return row if await family_is_active(db, row.family_id) else None
        await revoke_family(db, row.family_id)  # re-use of a rotated token: assume theft
        return None
    if row.expires_at <= now:
        return None
    row.revoked_at = now
    await db.commit()
    return row


async def family_is_active(db: AsyncSession, family_id: Optional[str]) -> bool:
    if not family_id:
        return False
    row = (await db.execute(
        select(RefreshToken.id).where(
            RefreshToken.family_id == family_id,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > utcnow(),
        ).limit(1)
    )).scalar_one_or_none()
    return row is not None
