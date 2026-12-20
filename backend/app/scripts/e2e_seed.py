"""Seed a firm and an Associate for the Playwright smoke test. Development only.

    ENVIRONMENT=development python -m app.scripts.e2e_seed
"""
import asyncio
import os

from sqlalchemy import select

from app.auth.jwt import hash_password
from app.config import settings
from app.database import AsyncSessionLocal
from app.migrate import run_migrations
from app.models import Tenant, User, UserRole

EMAIL = os.getenv("E2E_EMAIL", "e2e.associate@lexpro.test")
ACCOUNTS_EMAIL = os.getenv("E2E_ACCOUNTS_EMAIL", "e2e.accounts@lexpro.test")
PASSWORD = os.getenv("E2E_PASSWORD", "Smoke-Test-Pass-2027")


async def main() -> None:
    if not settings.is_development:
        raise SystemExit("e2e_seed only runs with ENVIRONMENT=development")
    await run_migrations()
    async with AsyncSessionLocal() as db:
        if (await db.execute(select(User).where(User.email == EMAIL))).scalar_one_or_none():
            print("E2E user already exists")
            return
        firm = Tenant(name="Smoke Test Advocates", onboarding_complete=True)
        db.add(firm)
        await db.flush()
        db.add(User(tenant_id=firm.id, name="Smoke Associate", email=EMAIL,
                    hashed_password=hash_password(PASSWORD), role=UserRole.associate))
        db.add(User(tenant_id=firm.id, name="Smoke Accounts", email=ACCOUNTS_EMAIL,
                    hashed_password=hash_password(PASSWORD), role=UserRole.accounts))
        await db.commit()
    print(f"Seeded {EMAIL} and {ACCOUNTS_EMAIL}")


if __name__ == "__main__":
    asyncio.run(main())
