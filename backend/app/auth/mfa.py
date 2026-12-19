"""TOTP second factor (RFC 6238) with single-use recovery codes."""
import hashlib
import json
import secrets
import time
from typing import Optional

import pyotp

from app.config import settings
from app.crypto import decrypt, encrypt
from app.models import UserMFA

RECOVERY_CODE_COUNT = 10


def new_secret() -> str:
    return pyotp.random_base32()


def provisioning_uri(secret: str, email: str, firm_name: str) -> str:
    return pyotp.TOTP(secret).provisioning_uri(name=email, issuer_name=f"{settings.MFA_ISSUER} ({firm_name})")


def encrypt_secret(secret: str) -> str:
    return encrypt(secret)


def _normalise(code: str) -> str:
    return "".join(ch for ch in (code or "") if ch.isalnum()).lower()


def _hash_code(code: str) -> str:
    return hashlib.sha256(_normalise(code).encode()).hexdigest()


def generate_recovery_codes() -> tuple[list[str], str]:
    """Return (codes to show once, JSON of their hashes to store)."""
    codes = []
    for _ in range(RECOVERY_CODE_COUNT):
        raw = secrets.token_hex(5)  # 10 hex chars
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes, json.dumps([_hash_code(c) for c in codes])


def recovery_codes_remaining(mfa: UserMFA) -> int:
    return len(json.loads(mfa.recovery_codes or "[]"))


def verify_totp(mfa: UserMFA, code: str) -> bool:
    """Accept the current 30-second step or one either side, never the same step twice."""
    digits = _normalise(code)
    if len(digits) != 6 or not digits.isdigit():
        return False
    totp = pyotp.TOTP(decrypt(mfa.secret_encrypted))
    now_step = int(time.time()) // 30
    for step in (now_step - 1, now_step, now_step + 1):
        if mfa.last_used_step is not None and step <= mfa.last_used_step:
            continue
        if secrets.compare_digest(totp.at(step * 30), digits):
            mfa.last_used_step = step
            return True
    return False


def use_recovery_code(mfa: UserMFA, code: str) -> bool:
    hashes = json.loads(mfa.recovery_codes or "[]")
    h = _hash_code(code)
    if h in hashes:
        hashes.remove(h)
        mfa.recovery_codes = json.dumps(hashes)
        return True
    return False


def verify_any(mfa: UserMFA, code: str) -> Optional[str]:
    """Returns "totp", "recovery" or None."""
    if verify_totp(mfa, code):
        return "totp"
    if use_recovery_code(mfa, code):
        return "recovery"
    return None
