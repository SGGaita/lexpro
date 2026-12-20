"""Guards so one firm's records can never point at another firm's records."""
from typing import Optional

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Case, Client, User

# Fields that reference other tenant-owned rows, and what they point at.
REFERENCES = {
    "client_id": (Client, "Client"),
    "case_id": (Case, "Case"),
    "assigned_user_id": (User, "Staff member"),
    "lawyer_id": (User, "Staff member"),
}


async def ensure_in_tenant(db: AsyncSession, tenant_id: str, model, record_id: Optional[str], label: str) -> None:
    """404 unless ``record_id`` is empty or names a row of ``model`` in this firm."""
    if not record_id:
        return
    found = await db.scalar(select(model.id).where(model.id == record_id, model.tenant_id == tenant_id))
    if not found:
        raise HTTPException(status_code=404, detail=f"{label} not found")


async def check_references(db: AsyncSession, tenant_id: str, data: dict) -> None:
    """Check every known reference field present in a create/update payload."""
    for field, (model, label) in REFERENCES.items():
        if data.get(field):
            await ensure_in_tenant(db, tenant_id, model, data[field], label)
