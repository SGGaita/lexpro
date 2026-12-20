"""Audit trail (issue #5).

``record_changes`` runs before every ORM flush and writes an ``AuditEvent`` for each
create, update and delete of client data, with a field-level before/after diff.
Who and where come from ``set_actor`` (called when a request is authenticated);
writes outside a request (scripts, seeding) are recorded without a user.

Bulk ``update()``/``delete()`` statements bypass the ORM and are not captured here;
code that uses them for client data must call ``log_event`` itself.
"""
from contextvars import ContextVar
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Optional

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from app.models import (
    AuditEvent,
    CalendarEvent,
    Case,
    Client,
    ClientKYC,
    Document,
    Invoice,
    InvoiceItem,
    Payment,
    StorageConfig,
    Tenant,
    TimeEntry,
    User,
    gen_uuid,
)


@dataclass
class Actor:
    tenant_id: Optional[str]
    user_id: Optional[str]
    user_name: Optional[str]
    ip_address: Optional[str]
    user_agent: Optional[str]


_actor: ContextVar[Optional[Actor]] = ContextVar("lexpro_audit_actor", default=None)


def set_actor(actor: Optional[Actor]) -> None:
    _actor.set(actor)


def current_actor() -> Optional[Actor]:
    return _actor.get()


# What to audit, how to name it, and which fields never to copy into the log.
AUDITED: dict[type, tuple[str, str]] = {
    Client: ("client", "name"),
    Case: ("case", "title"),
    Invoice: ("invoice", "number"),
    InvoiceItem: ("invoice_item", "description"),
    Payment: ("payment", "reference"),
    Document: ("document", "name"),
    CalendarEvent: ("event", "title"),
    TimeEntry: ("time_entry", "description"),
    ClientKYC: ("kyc", "id_type"),
    User: ("staff", "name"),
    Tenant: ("firm", "name"),
    StorageConfig: ("storage", "provider"),
}
SECRET_FIELDS = {"hashed_password", "secret_access_key", "access_key_id"}
SKIP_FIELDS = {"created_at", "updated_at"}
MASK = "•••"


def _plain(value):
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value


def _columns(obj):
    return [c.key for c in inspect(obj).mapper.column_attrs]


def _snapshot(obj) -> dict:
    out = {}
    for key in _columns(obj):
        if key in SKIP_FIELDS:
            continue
        val = getattr(obj, key)
        if val is None:
            continue
        out[key] = MASK if key in SECRET_FIELDS else _plain(val)
    return out


def _diff(obj) -> dict:
    state = inspect(obj)
    out = {}
    for key in _columns(obj):
        if key in SKIP_FIELDS:
            continue
        hist = state.attrs[key].history
        if not hist.has_changes():
            continue
        before = hist.deleted[0] if hist.deleted else None
        after = hist.added[0] if hist.added else None
        if _plain(before) == _plain(after):
            continue
        if key in SECRET_FIELDS:
            out[key] = [MASK, MASK]
        else:
            out[key] = [_plain(before), _plain(after)]
    return out


def _tenant_of(obj, actor: Optional[Actor]) -> Optional[str]:
    if isinstance(obj, Tenant):
        return obj.id
    return getattr(obj, "tenant_id", None) or (actor.tenant_id if actor else None)


def _event(obj, action: str, changes: Optional[dict], actor: Optional[Actor]) -> Optional[AuditEvent]:
    entity_type, label_attr = AUDITED[type(obj)]
    tenant_id = _tenant_of(obj, actor)
    if not tenant_id:
        return None
    label = getattr(obj, label_attr, None)
    return AuditEvent(
        id=gen_uuid(),
        tenant_id=tenant_id,
        user_id=actor.user_id if actor else None,
        user_name=actor.user_name if actor else None,
        action=action,
        entity_type=entity_type,
        entity_id=str(obj.id) if getattr(obj, "id", None) else None,
        entity_label=str(_plain(label))[:300] if label is not None else None,
        changes=changes or None,
        ip_address=actor.ip_address if actor else None,
        user_agent=actor.user_agent if actor else None,
        created_at=datetime.utcnow(),
    )


@event.listens_for(Session, "before_flush")
def record_changes(session: Session, flush_context, instances) -> None:
    actor = current_actor()
    events = []
    for obj in list(session.new):
        if type(obj) in AUDITED:
            if getattr(obj, "id", None) is None and "id" in _columns(obj):
                obj.id = gen_uuid()  # so the event can point at the new row
            events.append(_event(obj, "create", _snapshot(obj), actor))
    for obj in list(session.dirty):
        if type(obj) in AUDITED and session.is_modified(obj, include_collections=False):
            changes = _diff(obj)
            if changes:
                events.append(_event(obj, "update", changes, actor))
    for obj in list(session.deleted):
        if type(obj) in AUDITED:
            events.append(_event(obj, "delete", _snapshot(obj), actor))
    for e in events:
        if e is not None:
            session.add(e)


def log_event(session, action: str, entity_type: str, entity_id: Optional[str],
              entity_label: Optional[str] = None, changes: Optional[dict] = None,
              tenant_id: Optional[str] = None) -> None:
    """Explicit event for things the ORM can't see (views, downloads, bulk updates)."""
    actor = current_actor()
    session.add(AuditEvent(
        id=gen_uuid(),
        tenant_id=tenant_id or (actor.tenant_id if actor else None),
        user_id=actor.user_id if actor else None,
        user_name=actor.user_name if actor else None,
        action=action, entity_type=entity_type, entity_id=entity_id,
        entity_label=(entity_label or "")[:300] or None, changes=changes,
        ip_address=actor.ip_address if actor else None,
        user_agent=actor.user_agent if actor else None,
        created_at=datetime.utcnow(),
    ))
