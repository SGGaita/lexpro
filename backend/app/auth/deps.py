from typing import Optional

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import Actor, set_actor
from app.auth.jwt import decode_token
from app.auth.sessions import client_ip, family_is_active, mfa_enabled, require_csrf_header
from app.config import settings
from app.database import get_db
from app.models import Tenant, User
from app.observability import tag_user

# Bearer stays accepted for API clients and scripts; browsers use the httpOnly cookie.
bearer_scheme = HTTPBearer(auto_error=False)

MFA_SETUP_REQUIRED = "mfa_setup_required"


def _unauthorised(detail: str = "Not authenticated") -> HTTPException:
    return HTTPException(status.HTTP_401_UNAUTHORIZED, detail=detail, headers={"WWW-Authenticate": "Bearer"})


async def _authenticate(request: Request, credentials: Optional[HTTPAuthorizationCredentials], db: AsyncSession) -> User:
    token, from_cookie = None, False
    if credentials and credentials.scheme.lower() == "bearer":
        token = credentials.credentials
    else:
        token = request.cookies.get(settings.ACCESS_COOKIE_NAME)
        from_cookie = token is not None
    if not token:
        raise _unauthorised()
    if from_cookie:
        require_csrf_header(request)

    payload = decode_token(token, "access")
    if not payload or not payload.get("sub"):
        raise _unauthorised("Invalid or expired token")

    # Session must not have been logged out / revoked (covers stolen-cookie reuse after logout).
    if not await family_is_active(db, payload.get("sid")):
        raise _unauthorised("Session has ended")

    user = (await db.execute(
        select(User).where(User.id == payload["sub"], User.is_active == True)  # noqa: E712
    )).scalar_one_or_none()
    if not user or user.tenant_id != payload.get("tid"):
        raise _unauthorised("User not found")

    # A user who has a second factor can only use sessions that passed it.
    if not payload.get("mfa") and await mfa_enabled(db, user.id):
        raise _unauthorised("Second factor required")

    request.state.auth = payload
    tag_user(user.id, user.tenant_id)
    set_actor(Actor(
        tenant_id=user.tenant_id, user_id=user.id, user_name=user.name,
        ip_address=client_ip(request), user_agent=(request.headers.get("user-agent") or "")[:300],
    ))
    return user


async def get_session_user(
    request: Request,
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(bearer_scheme),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Authenticated user, even if they still have to enrol a second factor.
    Only for /auth/* endpoints (session info, enrolment, logout)."""
    return await _authenticate(request, credentials, db)


async def get_current_user(
    request: Request,
    user: User = Depends(get_session_user),
) -> User:
    """Authenticated user with a complete session (second factor enrolled where required)."""
    if request.state.auth.get("setup"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail=MFA_SETUP_REQUIRED)
    return user


async def get_current_tenant(
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Tenant:
    result = await db.execute(select(Tenant).where(Tenant.id == current_user.tenant_id, Tenant.is_active == True))  # noqa: E712
    tenant = result.scalar_one_or_none()
    if not tenant:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Tenant not found or inactive")
    return tenant


def require_role(*roles: str):
    """Dependency factory — restricts endpoint to specific roles."""
    async def checker(current_user: User = Depends(get_current_user)):
        if current_user.role.value not in roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Role '{current_user.role.value}' is not permitted for this action",
            )
        return current_user
    return checker
