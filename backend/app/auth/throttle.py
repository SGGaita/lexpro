"""Failed-attempt throttling for login and second-factor checks, stored in Postgres."""
from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import delete
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.sessions import utcnow
from app.config import settings
from app.models import AuthThrottle


def login_keys(email: str, ip: str) -> list[tuple[str, int]]:
    return [
        (f"acct:{email.strip().lower()}|{ip}", settings.LOGIN_MAX_FAILURES),
        (f"ip:{ip}", settings.LOGIN_IP_MAX_FAILURES),
    ]


def mfa_keys(user_id: str) -> list[tuple[str, int]]:
    return [(f"mfa:{user_id}", settings.LOGIN_MAX_FAILURES)]


async def ensure_not_locked(db: AsyncSession, keys: list[tuple[str, int]]) -> None:
    now = utcnow()
    for key, _ in keys:
        row = await db.get(AuthThrottle, key)
        if row and row.locked_until and row.locked_until > now:
            retry = int((row.locked_until - now).total_seconds()) + 1
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many failed attempts. Try again in {max(1, retry // 60)} minute(s).",
                headers={"Retry-After": str(retry)},
            )


async def record_failure(db: AsyncSession, keys: list[tuple[str, int]]) -> None:
    now = utcnow()
    window = timedelta(minutes=settings.LOGIN_WINDOW_MINUTES)
    for key, limit in keys:
        row = await db.get(AuthThrottle, key)
        if row is None:
            row = AuthThrottle(key=key, failures=0, window_start=now)
            db.add(row)
        if now - row.window_start > window or (row.locked_until and row.locked_until <= now):
            row.failures, row.window_start, row.locked_until = 0, now, None
        row.failures += 1
        if row.failures >= limit:
            row.locked_until = now + timedelta(minutes=settings.LOGIN_LOCKOUT_MINUTES)
    await db.commit()


async def clear(db: AsyncSession, keys: list[tuple[str, int]]) -> None:
    """Reset per-account counters after success (the per-IP counter is left to expire)."""
    names = [k for k, _ in keys if not k.startswith("ip:")]
    if names:
        await db.execute(delete(AuthThrottle).where(AuthThrottle.key.in_(names)))
        await db.commit()
