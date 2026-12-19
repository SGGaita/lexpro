"""Authentication: cookie sessions, firm selection, second factor, refresh and logout."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import mfa as totp
from app.auth import throttle
from app.auth.deps import get_session_user
from app.auth.permissions import Perm, permissions_for, require_permission
from app.auth.jwt import burn_password_check, create_mfa_challenge_token, decode_token, verify_password
from app.auth.sessions import (
    MFA_COOKIE_NAME, clear_session_cookies, client_ip, issue_session,
    require_csrf_header, revoke_family, revoke_user_sessions, rotate_refresh_token,
    set_mfa_challenge_cookie,
)
from app.auth.sessions import utcnow
from app.config import settings
from app.database import get_db
from app.models import Tenant, User, UserMFA
from app.schemas import LoginRequest, TenantOut, UserOut

router = APIRouter(prefix="/auth", tags=["Auth"])


class CodeRequest(BaseModel):
    code: str = Field(min_length=6, max_length=20)


class DisableMFARequest(BaseModel):
    password: str
    code: str = Field(min_length=6, max_length=20)


def _firm_summary(t: Tenant) -> dict:
    return {"id": t.id, "name": t.name, "logo": t.logo, "color": t.color, "location": t.location}


async def _session_payload(db: AsyncSession, user: User, flags: dict) -> dict:
    tenant = await db.get(Tenant, user.tenant_id)
    return {
        "status": "ok",
        "user": UserOut.model_validate(user).model_dump(),
        "tenant": TenantOut.model_validate(tenant).model_dump(),
        "mfa_setup_required": flags["mfa_setup_required"],
        "permissions": sorted(p.value for p in permissions_for(user.role)),
    }


# ─── Login ────────────────────────────────────────────────────────────────────

@router.post("/login")
async def login(payload: LoginRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    """Password step.

    Returns one of:
      * ``{"status": "ok", user, tenant, mfa_setup_required}`` with session cookies set;
      * ``{"status": "select_firm", "firms": [...]}`` when the email and password match an
        account in more than one firm — call again with ``tenant_id``;
      * ``{"status": "mfa_required"}`` with a 5-minute challenge cookie — then call
        ``/auth/mfa/verify``.
    """
    require_csrf_header(request)
    keys = throttle.login_keys(payload.email, client_ip(request))
    await throttle.ensure_not_locked(db, keys)

    rows = (await db.execute(
        select(User, Tenant)
        .join(Tenant, Tenant.id == User.tenant_id)
        .where(
            func.lower(User.email) == payload.email.strip().lower(),
            User.is_active == True,   # noqa: E712
            Tenant.is_active == True,  # noqa: E712
        )
    )).all()

    if not rows:
        burn_password_check(payload.password)
    matches = [(u, t) for u, t in rows if verify_password(payload.password, u.hashed_password)]
    if payload.tenant_id:
        matches = [(u, t) for u, t in matches if t.id == payload.tenant_id]

    if not matches:
        await throttle.record_failure(db, keys)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    await throttle.clear(db, keys)

    if len(matches) > 1:
        firms = sorted((_firm_summary(t) for _, t in matches), key=lambda f: f["name"].lower())
        return {"status": "select_firm", "firms": firms}

    user, _tenant = matches[0]
    mfa_row = await db.get(UserMFA, user.id)
    if mfa_row and mfa_row.enabled_at:
        set_mfa_challenge_cookie(response, create_mfa_challenge_token(user.id, user.tenant_id))
        return {"status": "mfa_required"}

    flags = await issue_session(response, db, user, request, mfa_verified=False)
    return await _session_payload(db, user, flags)


@router.post("/mfa/verify")
async def verify_second_factor(body: CodeRequest, request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    """Second step of login: a 6-digit authenticator code or a recovery code."""
    require_csrf_header(request)
    claims = decode_token(request.cookies.get(MFA_COOKIE_NAME, ""), "mfa")
    if not claims:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Sign-in step expired. Enter your password again.")

    keys = throttle.mfa_keys(claims["sub"])
    await throttle.ensure_not_locked(db, keys)

    user = await db.get(User, claims["sub"])
    mfa_row = await db.get(UserMFA, claims["sub"])
    if not user or not user.is_active or user.tenant_id != claims.get("tid") or not (mfa_row and mfa_row.enabled_at):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Sign-in step expired. Enter your password again.")

    method = totp.verify_any(mfa_row, body.code)
    if not method:
        await db.commit()  # keep any state change, then count the failure
        await throttle.record_failure(db, keys)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="That code didn't work. Try the current code from your app.")
    await db.commit()
    await throttle.clear(db, keys)

    flags = await issue_session(response, db, user, request, mfa_verified=True)
    out = await _session_payload(db, user, flags)
    if method == "recovery":
        out["recovery_codes_remaining"] = totp.recovery_codes_remaining(mfa_row)
    return out


# ─── Session ──────────────────────────────────────────────────────────────────

@router.post("/refresh")
async def refresh(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    require_csrf_header(request)
    old = await rotate_refresh_token(db, request.cookies.get(settings.REFRESH_COOKIE_NAME))
    user = await db.get(User, old.user_id) if old else None
    tenant = await db.get(Tenant, user.tenant_id) if user else None
    if not old or not user or not user.is_active or not tenant or not tenant.is_active:
        expired = JSONResponse({"detail": "Session expired. Please sign in again."}, status_code=401)
        clear_session_cookies(expired)
        return expired
    flags = await issue_session(response, db, user, request, mfa_verified=old.mfa_verified, family_id=old.family_id)
    return await _session_payload(db, user, flags)


@router.post("/logout", status_code=204)
async def logout(request: Request, response: Response, db: AsyncSession = Depends(get_db)):
    require_csrf_header(request)
    raw = request.cookies.get(settings.REFRESH_COOKIE_NAME)
    if raw:
        row = await rotate_refresh_token(db, raw)
        if row:
            await revoke_family(db, row.family_id)
    claims = decode_token(request.cookies.get(settings.ACCESS_COOKIE_NAME, ""), "access")
    if claims and claims.get("sid"):
        await revoke_family(db, claims["sid"])
    clear_session_cookies(response)
    response.status_code = 204
    return response


@router.get("/session")
async def session_info(request: Request, user: User = Depends(get_session_user), db: AsyncSession = Depends(get_db)):
    """Who is signed in. Used by the app on load instead of anything in localStorage."""
    return await _session_payload(db, user, {"mfa_setup_required": bool(request.state.auth.get("setup"))})


@router.get("/me", response_model=UserOut)
async def get_me(current_user: User = Depends(get_session_user)):
    return UserOut.model_validate(current_user)


# ─── Second factor management ─────────────────────────────────────────────────

@router.get("/mfa")
async def mfa_status(user: User = Depends(get_session_user), db: AsyncSession = Depends(get_db)):
    row = await db.get(UserMFA, user.id)
    enabled = bool(row and row.enabled_at)
    return {
        "enabled": enabled,
        "required": user.role.value in settings.mfa_required_roles,
        "recovery_codes_remaining": totp.recovery_codes_remaining(row) if enabled else 0,
        "enabled_at": row.enabled_at if enabled else None,
    }


@router.post("/mfa/setup")
async def mfa_setup(request: Request, user: User = Depends(get_session_user), db: AsyncSession = Depends(get_db)):
    """Start enrolment: returns a new secret and otpauth:// URI to show as a QR code."""
    row = await db.get(UserMFA, user.id)
    if row and row.enabled_at:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Two-step verification is already on.")
    secret = totp.new_secret()
    if row is None:
        row = UserMFA(user_id=user.id, secret_encrypted=totp.encrypt_secret(secret))
        db.add(row)
    else:
        row.secret_encrypted, row.last_used_step = totp.encrypt_secret(secret), None
    tenant = await db.get(Tenant, user.tenant_id)
    await db.commit()
    return {"secret": secret, "otpauth_uri": totp.provisioning_uri(secret, user.email, tenant.name)}


@router.post("/mfa/enable")
async def mfa_enable(body: CodeRequest, request: Request, response: Response,
                     user: User = Depends(get_session_user), db: AsyncSession = Depends(get_db)):
    """Finish enrolment with the first code. Returns recovery codes (shown once) and
    signs out the user's other sessions, which never passed the second factor."""
    row = await db.get(UserMFA, user.id)
    if not row or row.enabled_at:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Start set-up first.")
    if not totp.verify_totp(row, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="That code didn't match. Check your phone's time is set automatically and try again.")
    codes, hashes = totp.generate_recovery_codes()
    row.enabled_at, row.recovery_codes = utcnow(), hashes
    await db.commit()

    await revoke_user_sessions(db, user.id)
    flags = await issue_session(response, db, user, request, mfa_verified=True)
    return {"recovery_codes": codes, **(await _session_payload(db, user, flags))}


@router.post("/mfa/recovery-codes")
async def mfa_new_recovery_codes(body: CodeRequest, user: User = Depends(get_session_user), db: AsyncSession = Depends(get_db)):
    row = await db.get(UserMFA, user.id)
    if not row or not row.enabled_at:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Two-step verification is off.")
    if not totp.verify_totp(row, body.code):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="That code didn't work.")
    codes, row.recovery_codes = totp.generate_recovery_codes()
    await db.commit()
    return {"recovery_codes": codes}


@router.post("/mfa/disable", status_code=204)
async def mfa_disable(body: DisableMFARequest, request: Request, response: Response,
                      user: User = Depends(get_session_user), db: AsyncSession = Depends(get_db)):
    if user.role.value in settings.mfa_required_roles:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Your role requires two-step verification.")
    row = await db.get(UserMFA, user.id)
    if not row or not row.enabled_at:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Two-step verification is off.")
    if not verify_password(body.password, user.hashed_password) or not totp.verify_any(row, body.code):
        await db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Password or code is wrong.")
    await db.delete(row)
    await db.commit()
    response.status_code = 204
    return response


@router.post("/mfa/reset/{user_id}", status_code=204)
async def mfa_reset_for_user(user_id: str, response: Response,
                             admin: User = Depends(require_permission(Perm.STAFF_MANAGE)), db: AsyncSession = Depends(get_db)):
    """Firm admin clears a colleague's second factor (lost phone). Their sessions end and,
    if their role requires it, they must enrol again at next sign-in."""
    target = await db.get(User, user_id)
    if not target or target.tenant_id != admin.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="User not found")
    if target.id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Ask another admin to reset your own two-step verification.")
    row = await db.get(UserMFA, target.id)
    if row:
        await db.delete(row)
        await db.commit()
    await revoke_user_sessions(db, target.id)
    response.status_code = 204
    return response
