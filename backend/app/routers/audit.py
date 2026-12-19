"""Read-only audit log for a firm (issue #5): list with filters, CSV export."""
import csv
import io
import json
from datetime import datetime, timedelta
from typing import List, Optional

from fastapi import APIRouter, Depends, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.deps import get_current_tenant
from app.auth.permissions import Perm, require_permission
from app.database import get_db
from app.models import AuditEvent, Tenant
from app.pagination import Page, page_params, paginate

router = APIRouter(prefix="/audit", tags=["Audit"],
                   dependencies=[Depends(require_permission(Perm.AUDIT_VIEW))])

EXPORT_MAX_ROWS = 50_000


class AuditEventOut(BaseModel):
    id: str
    user_id: Optional[str]
    user_name: Optional[str]
    action: str
    entity_type: str
    entity_id: Optional[str]
    entity_label: Optional[str]
    changes: Optional[dict]
    ip_address: Optional[str]
    user_agent: Optional[str]
    created_at: datetime

    model_config = {"from_attributes": True}


def _filtered(tenant_id: str, user_id, entity_type, entity_id, action, date_from, date_to):
    q = select(AuditEvent).where(AuditEvent.tenant_id == tenant_id)  # never another firm's events
    if user_id:
        q = q.where(AuditEvent.user_id == user_id)
    if entity_type:
        q = q.where(AuditEvent.entity_type == entity_type)
    if entity_id:
        q = q.where(AuditEvent.entity_id == entity_id)
    if action:
        q = q.where(AuditEvent.action == action)
    if date_from:
        q = q.where(AuditEvent.created_at >= date_from)
    if date_to:
        # A bare date means "through the end of that day".
        end = date_to + timedelta(days=1) if date_to.time() == datetime.min.time() else date_to
        q = q.where(AuditEvent.created_at < end)
    return q.order_by(AuditEvent.created_at.desc(), AuditEvent.id)


class Filters:
    def __init__(
        self,
        user_id: Optional[str] = None,
        entity_type: Optional[str] = None,
        entity_id: Optional[str] = None,
        action: Optional[str] = Query(None, pattern="^(create|update|delete|view|download)$"),
        date_from: Optional[datetime] = None,
        date_to: Optional[datetime] = None,
    ):
        self.args = (user_id, entity_type, entity_id, action, date_from, date_to)


@router.get("", response_model=List[AuditEventOut])
async def list_audit_events(
    response: Response,
    filters: Filters = Depends(),
    page: Page = Depends(page_params),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    rows = await paginate(db, _filtered(tenant.id, *filters.args), page, response)
    return [AuditEventOut.model_validate(e) for (e,) in rows]


@router.get("/export.csv")
async def export_audit_events(
    filters: Filters = Depends(),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(_filtered(tenant.id, *filters.args).limit(EXPORT_MAX_ROWS))
    events = result.scalars().all()

    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["time_utc", "user", "user_id", "action", "entity_type", "entity_id", "entity",
                "changes", "ip_address", "user_agent"])
    for e in events:
        w.writerow([
            e.created_at.isoformat(timespec="seconds"), e.user_name or "", e.user_id or "", e.action,
            e.entity_type, e.entity_id or "", _safe(e.entity_label), _safe(json.dumps(e.changes, ensure_ascii=False) if e.changes else ""),
            e.ip_address or "", _safe(e.user_agent),
        ])
    stamp = datetime.utcnow().strftime("%Y%m%d-%H%M")
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="lexpro-audit-{stamp}.csv"'},
    )


def _safe(value) -> str:
    """Stop spreadsheet formula injection: cells starting with = + - @ are prefixed with '."""
    s = "" if value is None else str(value)
    return "'" + s if s[:1] in ("=", "+", "-", "@", "\t", "\r") else s
