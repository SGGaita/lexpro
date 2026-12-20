import logging
import os
import re
import secrets
from typing import Literal

from cryptography.fernet import Fernet
from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

logger = logging.getLogger("lexpro.config")

# Values that must never be used outside local development.
_INSECURE_SECRET_KEYS = {
    "",
    "super-secret-change-in-production-please",
    "change-this-in-production",
    "change-this-to-a-random-256-bit-secret",
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Environment: development | staging | production
    ENVIRONMENT: Literal["development", "staging", "production"] = "development"
    DEBUG: bool = False

    # Dev-only admin endpoints (/api/v1/admin/*). Only honoured when ENVIRONMENT=development.
    ENABLE_ADMIN_ROUTES: bool = False

    # Database
    DATABASE_URL: str = "postgresql+asyncpg://postgres:postgres@localhost:5432/lexprodb"

    # Apply Alembic migrations when the app starts (needed on Vercel, which has no
    # entrypoint). Docker runs `python -m app.migrate` first and turns this off.
    RUN_MIGRATIONS_ON_STARTUP: bool = True

    # Observability (issue #8)
    LOG_FORMAT: str = ""            # "json" or "text"; default json outside development
    LOG_LEVEL: str = "INFO"
    SENTRY_DSN: str = ""            # error tracking is off unless set
    SENTRY_TRACES_SAMPLE_RATE: float = 0.0
    RELEASE: str = os.getenv("VERCEL_GIT_COMMIT_SHA", "")[:12]

    # JWT — must be set (>= 32 chars) outside development
    SECRET_KEY: str = ""
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 15
    REFRESH_TOKEN_EXPIRE_DAYS: int = 14

    # Sessions live in httpOnly cookies. Secure is forced on outside development.
    ACCESS_COOKIE_NAME: str = "lexpro_access"
    REFRESH_COOKIE_NAME: str = "lexpro_refresh"
    CSRF_HEADER_NAME: str = "X-LexPro-CSRF"

    # Login throttling (per email+IP, and per IP)
    LOGIN_MAX_FAILURES: int = 5
    LOGIN_IP_MAX_FAILURES: int = 30
    LOGIN_WINDOW_MINUTES: int = 15
    LOGIN_LOCKOUT_MINUTES: int = 15

    # Roles that must enrol a second factor (comma-separated UserRole values)
    MFA_REQUIRED_ROLES: str = "Admin,Senior Partner,Partner"
    MFA_ISSUER: str = "LexPro"

    # App
    APP_NAME: str = "LexPro API"
    CORS_ORIGINS: list[str] = [
        "http://localhost",
        "http://localhost:3000",
        "http://127.0.0.1",
        "http://127.0.0.1:3000",
    ]

    # Google Calendar OAuth
    GOOGLE_CLIENT_ID: str = ""
    GOOGLE_CLIENT_SECRET: str = ""
    GOOGLE_REDIRECT_URI: str = "http://localhost/api/v1/gcal/oauth/callback"
    APP_BASE_URL: str = "http://localhost"

    # Fernet key used to encrypt stored storage credentials.
    # Generate with: python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
    ENCRYPTION_KEY: str = ""
    # Comma-separated previous keys, still accepted for decryption while rotating.
    ENCRYPTION_KEYS_OLD: str = ""

    # Cloudflare R2 — LexPro managed (default storage for all tenants on managed plan)
    R2_ACCOUNT_ID: str = ""
    R2_ACCESS_KEY_ID: str = ""
    R2_SECRET_ACCESS_KEY: str = ""
    R2_BUCKET_NAME: str = "lexpro-documents"

    @property
    def async_database_url(self) -> str:
        """DATABASE_URL in the form SQLAlchemy + asyncpg expects.

        Hosted Postgres providers (Neon via the Vercel Marketplace, Supabase, …) hand out
        ``postgres://`` or ``postgresql://`` URLs with libpq options such as
        ``sslmode=require`` and ``channel_binding``. asyncpg understands neither, so the
        scheme is rewritten and those options are dropped (TLS is set in ``db_connect_args``).
        """
        url = self.DATABASE_URL.strip()
        url = re.sub(r"^postgres(ql)?(\+\w+)?://", "postgresql+asyncpg://", url)
        base, _, query = url.partition("?")
        keep = [kv for kv in query.split("&") if kv and kv.split("=")[0] not in ("sslmode", "channel_binding")]
        return base + ("?" + "&".join(keep) if keep else "")

    @property
    def db_requires_ssl(self) -> bool:
        url = self.DATABASE_URL
        return "sslmode=require" in url or "sslmode=verify" in url or (
            not self.is_development and "localhost" not in url and "@db:" not in url
        )

    @property
    def db_uses_pooler(self) -> bool:
        """PgBouncer-style poolers (e.g. Neon's ``-pooler`` host) don't support prepared statements."""
        return "-pooler" in self.DATABASE_URL or "pgbouncer=true" in self.DATABASE_URL

    @property
    def on_vercel(self) -> bool:
        return bool(os.getenv("VERCEL"))

    @property
    def is_development(self) -> bool:
        return self.ENVIRONMENT == "development"

    @property
    def cookie_secure(self) -> bool:
        return not self.is_development

    @property
    def mfa_required_roles(self) -> set[str]:
        return {r.strip() for r in self.MFA_REQUIRED_ROLES.split(",") if r.strip()}

    @property
    def admin_routes_enabled(self) -> bool:
        return self.is_development and self.ENABLE_ADMIN_ROUTES

    @model_validator(mode="after")
    def _check_secrets(self) -> "Settings":
        problems: list[str] = []

        if self.SECRET_KEY in _INSECURE_SECRET_KEYS or len(self.SECRET_KEY) < 32:
            if self.is_development:
                # Ephemeral key: tokens stop working on restart, which is fine locally.
                self.SECRET_KEY = secrets.token_urlsafe(48)
                logger.warning("SECRET_KEY not set; using a random key for this process (development only).")
            else:
                problems.append("SECRET_KEY must be set to a random value of at least 32 characters")

        if self.ENCRYPTION_KEY:
            try:
                Fernet(self.ENCRYPTION_KEY.encode())
            except Exception:
                problems.append("ENCRYPTION_KEY is not a valid Fernet key")
        elif not self.is_development:
            problems.append("ENCRYPTION_KEY must be set")

        for old in self.old_encryption_keys:
            try:
                Fernet(old.encode())
            except Exception:
                problems.append("ENCRYPTION_KEYS_OLD contains an invalid Fernet key")
                break

        if not self.is_development and self.DEBUG:
            problems.append("DEBUG must be false outside development")

        if problems:
            raise ValueError(f"Insecure configuration for ENVIRONMENT={self.ENVIRONMENT}: " + "; ".join(problems))
        return self

    @property
    def old_encryption_keys(self) -> list[str]:
        return [k.strip() for k in self.ENCRYPTION_KEYS_OLD.split(",") if k.strip()]


settings = Settings()
