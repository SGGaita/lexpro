"""
All resource routers — one file for brevity.
Each router is a separate APIRouter and registered individually in main.py.
"""

from datetime import datetime
from decimal import Decimal
from pathlib import Path
from typing import List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from sqlalchemy import func, select
from sqlalchemy import update as sa_update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import log_event
from app.auth.deps import get_current_tenant, get_current_user
from app.auth.jwt import hash_password
from app.auth.permissions import Perm, has_permission, require_permission
from app.database import get_db
from app.models import (
    CalendarEvent,
    Case,
    CasePriority,
    CaseStatus,
    Client,
    Document,
    DocumentType,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    StorageConfig,
    Tenant,
    TimeEntry,
    User,
    UserRole,
    gen_uuid,
)
from app.money import line_amount
from app.pagination import Page, page_params, paginate
from app.schemas import (
    CaseCreate,
    CaseOut,
    CaseUpdate,
    ClientCreate,
    ClientOut,
    ClientUpdate,
    DocumentCreate,
    DocumentOut,
    EventCreate,
    EventOut,
    EventUpdate,
    InvoiceCreate,
    InvoiceOut,
    InvoiceUpdate,
    TimeEntryCreate,
    TimeEntryOut,
    TimeEntryUpdate,
    UserCreate,
    UserOut,
    UserUpdate,
)
from app.tenancy import check_references

# ─── Helpers ──────────────────────────────────────────────────────────────────

def not_found(resource: str):
    return HTTPException(status_code=404, detail=f"{resource} not found")

def tenant_filter(query, model, tenant_id: str):
    return query.where(model.tenant_id == tenant_id)


# ─── Clients ──────────────────────────────────────────────────────────────────

clients_router = APIRouter(prefix="/clients", tags=["Clients"])

@clients_router.get("", response_model=List[ClientOut], dependencies=[Depends(require_permission(Perm.CLIENTS_VIEW))])
async def list_clients(
    response: Response,
    search: Optional[str] = None,
    type: Optional[str] = None,
    page: Page = Depends(page_params),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    case_counts = (select(Case.client_id, func.count(Case.id).label("n"))
                   .where(Case.tenant_id == tenant.id).group_by(Case.client_id).subquery())
    billed = (select(Invoice.client_id, func.sum(Invoice.amount).label("total"))
              .where(Invoice.tenant_id == tenant.id).group_by(Invoice.client_id).subquery())
    q = (select(Client, func.coalesce(case_counts.c.n, 0), func.coalesce(billed.c.total, 0))
         .outerjoin(case_counts, case_counts.c.client_id == Client.id)
         .outerjoin(billed, billed.c.client_id == Client.id)
         .where(Client.tenant_id == tenant.id))
    if search:
        q = q.where(Client.name.ilike(f"%{search}%") | Client.contact.ilike(f"%{search}%"))
    if type:
        q = q.where(Client.type == type)
    rows = await paginate(db, q.order_by(Client.name, Client.id), page, response)
    out = []
    for client, case_count, total_billed in rows:
        d = ClientOut.model_validate(client)
        d.case_count, d.total_billed = case_count, total_billed
        out.append(d)
    return out

@clients_router.post("", response_model=ClientOut, status_code=201, dependencies=[Depends(require_permission(Perm.CLIENTS_CREATE))])
async def create_client(
    body: ClientCreate,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    client = Client(tenant_id=tenant.id, **body.model_dump())
    db.add(client)
    await db.flush()
    await db.refresh(client)
    d = ClientOut.model_validate(client)
    d.case_count = 0
    d.total_billed = 0
    return d

@clients_router.get("/{client_id}", response_model=ClientOut, dependencies=[Depends(require_permission(Perm.CLIENTS_VIEW))])
async def get_client(
    client_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Client).where(Client.id == client_id, Client.tenant_id == tenant.id))
    client = result.scalar_one_or_none()
    if not client:
        raise not_found("Client")
    case_count   = await db.scalar(select(func.count(Case.id)).where(Case.client_id == client.id))
    total_billed = await db.scalar(select(func.coalesce(func.sum(Invoice.amount), 0)).where(Invoice.client_id == client.id)) or 0
    d = ClientOut.model_validate(client)
    d.case_count   = case_count or 0
    d.total_billed = total_billed
    return d

@clients_router.put("/{client_id}", response_model=ClientOut, dependencies=[Depends(require_permission(Perm.CLIENTS_EDIT))])
async def update_client(
    client_id: str,
    body: ClientUpdate,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Client).where(Client.id == client_id, Client.tenant_id == tenant.id))
    client = result.scalar_one_or_none()
    if not client:
        raise not_found("Client")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(client, k, v)
    await db.flush()
    await db.refresh(client)
    return ClientOut.model_validate(client)

@clients_router.delete("/{client_id}", status_code=204, dependencies=[Depends(require_permission(Perm.CLIENTS_DELETE))])
async def delete_client(
    client_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Client).where(Client.id == client_id, Client.tenant_id == tenant.id))
    client = result.scalar_one_or_none()
    if not client:
        raise not_found("Client")
    await db.delete(client)


# ─── Cases ────────────────────────────────────────────────────────────────────

cases_router = APIRouter(prefix="/cases", tags=["Cases"])

def _cases_query(tenant_id: str):
    """Cases with client and assignee names in one query."""
    return (select(Case, Client.name, User.name)
            .outerjoin(Client, Client.id == Case.client_id)
            .outerjoin(User, User.id == Case.assigned_user_id)
            .where(Case.tenant_id == tenant_id))


def _case_out(case: Case, client_name, assignee) -> CaseOut:
    d = CaseOut.model_validate(case)
    d.client_name, d.assigned_to = client_name, assignee
    return d


async def _enrich_case(case: Case, db: AsyncSession) -> CaseOut:
    d = CaseOut.model_validate(case)
    if case.client_id:
        r = await db.execute(select(Client.name).where(Client.id == case.client_id))
        d.client_name = r.scalar_one_or_none()
    if case.assigned_user_id:
        r = await db.execute(select(User.name).where(User.id == case.assigned_user_id))
        d.assigned_to = r.scalar_one_or_none()
    return d

@cases_router.get("", response_model=List[CaseOut], dependencies=[Depends(require_permission(Perm.CASES_VIEW))])
async def list_cases(
    response: Response,
    search: Optional[str] = None,
    status: Optional[CaseStatus] = None,
    priority: Optional[CasePriority] = None,
    client_id: Optional[str] = None,
    page: Page = Depends(page_params),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    q = _cases_query(tenant.id)
    if search:
        q = q.where(Case.title.ilike(f"%{search}%") | Case.case_no.ilike(f"%{search}%"))
    if status:
        q = q.where(Case.status == status)
    if priority:
        q = q.where(Case.priority == priority)
    if client_id:
        q = q.where(Case.client_id == client_id)
    rows = await paginate(db, q.order_by(Case.filed.desc(), Case.id), page, response)
    return [_case_out(*row) for row in rows]

@cases_router.get("/{case_id}", response_model=CaseOut, dependencies=[Depends(require_permission(Perm.CASES_VIEW))])
async def get_case(
    case_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Case).where(Case.id == case_id, Case.tenant_id == tenant.id))
    case = result.scalar_one_or_none()
    if not case:
        raise not_found("Case")
    return await _enrich_case(case, db)

@cases_router.post("", response_model=CaseOut, status_code=201, dependencies=[Depends(require_permission(Perm.CASES_CREATE))])
async def create_case(
    body: CaseCreate,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    await check_references(db, tenant.id, body.model_dump())
    case = Case(tenant_id=tenant.id, **body.model_dump())
    db.add(case)
    await db.flush()
    await db.refresh(case)
    return await _enrich_case(case, db)

@cases_router.put("/{case_id}", response_model=CaseOut, dependencies=[Depends(require_permission(Perm.CASES_EDIT))])
async def update_case(
    case_id: str,
    body: CaseUpdate,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Case).where(Case.id == case_id, Case.tenant_id == tenant.id))
    case = result.scalar_one_or_none()
    if not case:
        raise not_found("Case")
    await check_references(db, tenant.id, body.model_dump(exclude_none=True))
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(case, k, v)
    await db.flush()
    await db.refresh(case)
    return await _enrich_case(case, db)

@cases_router.delete("/{case_id}", status_code=204, dependencies=[Depends(require_permission(Perm.CASES_DELETE))])
async def delete_case(
    case_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Case).where(Case.id == case_id, Case.tenant_id == tenant.id))
    case = result.scalar_one_or_none()
    if not case:
        raise not_found("Case")
    await db.delete(case)


# ─── Billing / Invoices ───────────────────────────────────────────────────────

billing_router = APIRouter(prefix="/billing", tags=["Billing"])

async def _enrich_invoice(inv: Invoice, db: AsyncSession) -> InvoiceOut:
    from sqlalchemy.orm import selectinload
    result = await db.execute(
        select(Invoice).where(Invoice.id == inv.id).options(selectinload(Invoice.items))
    )
    inv = result.scalar_one()
    d = InvoiceOut.model_validate(inv)
    if inv.client_id:
        r = await db.execute(select(Client.name).where(Client.id == inv.client_id))
        d.client_name = r.scalar_one_or_none()
    return d

@billing_router.get("", response_model=List[InvoiceOut], dependencies=[Depends(require_permission(Perm.BILLING_VIEW))])
async def list_invoices(
    response: Response,
    status: Optional[InvoiceStatus] = None,
    client_id: Optional[str] = None,
    page: Page = Depends(page_params),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    from sqlalchemy.orm import selectinload
    q = (select(Invoice, Client.name)
         .outerjoin(Client, Client.id == Invoice.client_id)
         .where(Invoice.tenant_id == tenant.id)
         .options(selectinload(Invoice.items)))  # one extra query for all items on the page
    if status:
        q = q.where(Invoice.status == status)
    if client_id:
        q = q.where(Invoice.client_id == client_id)
    rows = await paginate(db, q.order_by(Invoice.issued.desc(), Invoice.id), page, response)
    out = []
    for inv, client_name in rows:
        d = InvoiceOut.model_validate(inv)
        d.client_name = client_name
        out.append(d)
    return out

@billing_router.post("", response_model=InvoiceOut, status_code=201, dependencies=[Depends(require_permission(Perm.BILLING_CREATE))])
async def create_invoice(
    body: InvoiceCreate,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    await check_references(db, tenant.id, {"client_id": body.client_id})
    for item in body.items:
        await check_references(db, tenant.id, {"case_id": item.case_id})
    items_data = body.model_dump(exclude={"items"})
    invoice = Invoice(tenant_id=tenant.id, **items_data)
    total = Decimal("0.00")
    for item_data in body.items:
        amount = line_amount(item_data.hours, item_data.rate)
        total += amount
        item = InvoiceItem(amount=amount, **item_data.model_dump())
        invoice.items.append(item)
    invoice.amount = total
    db.add(invoice)
    await db.flush()
    await db.refresh(invoice)
    return await _enrich_invoice(invoice, db)

@billing_router.put("/{invoice_id}", response_model=InvoiceOut, dependencies=[Depends(require_permission(Perm.BILLING_EDIT))])
async def update_invoice(
    invoice_id: str,
    body: InvoiceUpdate,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(Invoice).where(Invoice.id == invoice_id, Invoice.tenant_id == tenant.id))
    invoice = result.scalar_one_or_none()
    if not invoice:
        raise not_found("Invoice")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(invoice, k, v)
    # Auto-update status based on paid amount
    if body.paid is not None:
        if invoice.paid >= invoice.amount:
            invoice.status = InvoiceStatus.paid
        elif invoice.paid > 0:
            invoice.status = InvoiceStatus.partial
    await db.flush()
    await db.refresh(invoice)
    return await _enrich_invoice(invoice, db)


# ─── Documents ────────────────────────────────────────────────────────────────

documents_router = APIRouter(prefix="/documents", tags=["Documents"])


async def _enrich_doc(doc: Document, db: AsyncSession) -> DocumentOut:
    """Populate computed fields on DocumentOut."""
    d = DocumentOut.model_validate(doc)
    if doc.case_id:
        r = await db.execute(select(Case).where(Case.id == doc.case_id))
        case = r.scalar_one_or_none()
        if case:
            d.case_title = case.title
            if case.client_id:
                r2 = await db.execute(select(Client.name).where(Client.id == case.client_id))
                d.client_name = r2.scalar_one_or_none()
    if doc.uploaded_by_id:
        r = await db.execute(select(User.name).where(User.id == doc.uploaded_by_id))
        d.uploaded_by = r.scalar_one_or_none()
    return d


async def _get_storage(tenant_id: str, db: AsyncSession) -> Optional[StorageConfig]:
    r = await db.execute(select(StorageConfig).where(StorageConfig.tenant_id == tenant_id))
    return r.scalar_one_or_none()


@documents_router.get("", response_model=List[DocumentOut], dependencies=[Depends(require_permission(Perm.DOCUMENTS_VIEW))])
async def list_documents(
    response: Response,
    search: Optional[str] = None,
    type: Optional[DocumentType] = None,
    case_id: Optional[str] = None,
    page: Page = Depends(page_params),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    q = (select(Document, Case.title, Client.name, User.name)
         .outerjoin(Case, Case.id == Document.case_id)
         .outerjoin(Client, Client.id == Case.client_id)
         .outerjoin(User, User.id == Document.uploaded_by_id)
         .where(Document.tenant_id == tenant.id))
    if search:
        q = q.where(Document.name.ilike(f"%{search}%") | Document.tags.ilike(f"%{search}%"))
    if type:
        q = q.where(Document.type == type)
    if case_id:
        q = q.where(Document.case_id == case_id)
    rows = await paginate(db, q.order_by(Document.uploaded_at.desc(), Document.id), page, response)
    out = []
    for doc, case_title, client_name, uploader in rows:
        d = DocumentOut.model_validate(doc)
        d.case_title, d.client_name, d.uploaded_by = case_title, client_name, uploader
        out.append(d)
    return out

@documents_router.post("/upload", response_model=DocumentOut, status_code=201, dependencies=[Depends(require_permission(Perm.DOCUMENTS_UPLOAD))])
async def upload_document(
    file: UploadFile = File(...),
    name: Optional[str] = Form(None),
    type: DocumentType = Form(DocumentType.correspondence),
    case_id: Optional[str] = Form(None),
    tags: str = Form(""),
    current_user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    await check_references(db, tenant.id, {"case_id": case_id})
    """Upload a file to the tenant's configured storage and register a Document record."""
    from app.storage import upload_file as storage_upload

    doc_id = gen_uuid()
    file_name = name or file.filename or "untitled"
    storage_config = await _get_storage(tenant.id, db)

    file_path, size_str = await storage_upload(storage_config, tenant.id, doc_id, file)

    doc = Document(
        id=doc_id,
        tenant_id=tenant.id,
        uploaded_by_id=current_user.id,
        case_id=case_id or None,
        name=file_name,
        type=type,
        size=size_str,
        file_path=file_path,
        tags=tags,
    )
    db.add(doc)
    await db.flush()
    await db.refresh(doc)
    return await _enrich_doc(doc, db)


@documents_router.post("", response_model=DocumentOut, status_code=201, dependencies=[Depends(require_permission(Perm.DOCUMENTS_UPLOAD))])
async def create_document(
    body: DocumentCreate,
    current_user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    """Create a document metadata record without a file (legacy / manual entry)."""
    await check_references(db, tenant.id, body.model_dump())
    doc = Document(tenant_id=tenant.id, uploaded_by_id=current_user.id, **body.model_dump())
    db.add(doc)
    await db.flush()
    await db.refresh(doc)
    return await _enrich_doc(doc, db)


@documents_router.get("/{doc_id}/download", dependencies=[Depends(require_permission(Perm.DOCUMENTS_VIEW))])
async def download_document(
    doc_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    """Stream local file or redirect to presigned URL depending on tenant storage."""
    from app.storage import get_presigned_url

    result = await db.execute(
        select(Document).where(Document.id == doc_id, Document.tenant_id == tenant.id)
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise not_found("Document")
    log_event(db, "download", "document", doc.id, doc.name, tenant_id=tenant.id)
    if not doc.file_path:
        raise HTTPException(status_code=404, detail="No file associated with this document")

    storage_config = await _get_storage(tenant.id, db)
    presigned = get_presigned_url(storage_config, doc.file_path, doc.name)

    if presigned:
        return RedirectResponse(url=presigned)

    # lexpro_managed — stream from local filesystem
    local_path = Path(doc.file_path)
    if not local_path.exists():
        raise HTTPException(status_code=404, detail="File not found on disk")
    return FileResponse(
        str(local_path),
        filename=doc.name,
        media_type="application/octet-stream",
    )


@documents_router.delete("/{doc_id}", status_code=204, dependencies=[Depends(require_permission(Perm.DOCUMENTS_DELETE))])
async def delete_document(
    doc_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    from app.storage import delete_file as storage_delete

    result = await db.execute(
        select(Document).where(Document.id == doc_id, Document.tenant_id == tenant.id)
    )
    doc = result.scalar_one_or_none()
    if not doc:
        raise not_found("Document")

    file_path = doc.file_path
    await db.delete(doc)
    await db.flush()

    # Clean up the file after the DB row is gone
    storage_config = await _get_storage(tenant.id, db)
    await storage_delete(storage_config, file_path)


# ─── Calendar ─────────────────────────────────────────────────────────────────

calendar_router = APIRouter(prefix="/calendar", tags=["Calendar"])

@calendar_router.get("", response_model=List[EventOut], dependencies=[Depends(require_permission(Perm.CALENDAR_VIEW))])
async def list_events(
    response: Response,
    upcoming_only: bool = False,
    page: Page = Depends(page_params),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    q = (select(CalendarEvent, User.name, Case.title)
         .outerjoin(User, User.id == CalendarEvent.lawyer_id)
         .outerjoin(Case, Case.id == CalendarEvent.case_id)
         .where(CalendarEvent.tenant_id == tenant.id))
    if upcoming_only:
        q = q.where(CalendarEvent.date >= datetime.utcnow())
    rows = await paginate(db, q.order_by(CalendarEvent.date.asc(), CalendarEvent.id), page, response)
    out = []
    for event, lawyer_name, case_title in rows:
        d = EventOut.model_validate(event)
        d.lawyer_name, d.case_title = lawyer_name, case_title
        out.append(d)
    return out

async def _enrich_event(event: CalendarEvent, db: AsyncSession) -> EventOut:
    d = EventOut.model_validate(event)
    if event.lawyer_id:
        r = await db.execute(select(User.name).where(User.id == event.lawyer_id))
        d.lawyer_name = r.scalar_one_or_none()
    if event.case_id:
        r = await db.execute(select(Case.title).where(Case.id == event.case_id))
        d.case_title = r.scalar_one_or_none()
    return d


@calendar_router.post("", response_model=EventOut, status_code=201, dependencies=[Depends(require_permission(Perm.CALENDAR_EDIT))])
async def create_event(
    body: EventCreate,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    await check_references(db, tenant.id, body.model_dump())
    event = CalendarEvent(tenant_id=tenant.id, **body.model_dump())
    db.add(event)
    await db.flush()
    await db.refresh(event)
    enriched = await _enrich_event(event, db)
    await db.commit()
    # Auto-push to Google Calendar (non-blocking best-effort)
    try:
        from app.routers.gcal import push_event as gcal_push
        await gcal_push(event, db, case_title=enriched.case_title)
        await db.commit()
    except Exception:
        pass
    return enriched

@calendar_router.put("/{event_id}", response_model=EventOut, dependencies=[Depends(require_permission(Perm.CALENDAR_EDIT))])
async def update_event(
    event_id: str,
    body: EventUpdate,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(CalendarEvent).where(CalendarEvent.id == event_id, CalendarEvent.tenant_id == tenant.id))
    event = result.scalar_one_or_none()
    if not event:
        raise not_found("Event")
    await check_references(db, tenant.id, body.model_dump(exclude_none=True))
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(event, k, v)
    await db.flush()
    await db.refresh(event)
    enriched = await _enrich_event(event, db)
    await db.commit()
    # Auto-push update to Google Calendar
    try:
        from app.routers.gcal import push_event as gcal_push
        await gcal_push(event, db, case_title=enriched.case_title)
        await db.commit()
    except Exception:
        pass
    return enriched

@calendar_router.delete("/{event_id}", status_code=204, dependencies=[Depends(require_permission(Perm.CALENDAR_EDIT))])
async def delete_event(
    event_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(CalendarEvent).where(CalendarEvent.id == event_id, CalendarEvent.tenant_id == tenant.id))
    event = result.scalar_one_or_none()
    if not event:
        raise not_found("Event")
    google_event_id = event.google_event_id
    await db.delete(event)
    await db.commit()
    # Auto-delete from Google Calendar
    try:
        from app.routers.gcal import delete_event as gcal_delete
        await gcal_delete(tenant.id, google_event_id, db)
    except Exception:
        pass


# ─── Staff ────────────────────────────────────────────────────────────────────

staff_router = APIRouter(prefix="/staff", tags=["Staff"])


def _parse_role(value) -> UserRole:
    """Accept a role by display value ("Senior Partner") or name ("senior_partner")."""
    if isinstance(value, UserRole):
        return value
    for r in UserRole:
        if value in (r.value, r.name):
            return r
    raise HTTPException(status_code=422, detail=f"Unknown role: {value}. Use one of: {', '.join(r.value for r in UserRole)}.")


async def _admin_count(db: AsyncSession, tenant_id: str) -> int:
    return await db.scalar(
        select(func.count(User.id)).where(User.tenant_id == tenant_id, User.role == UserRole.admin, User.is_active == True)  # noqa: E712
    ) or 0

@staff_router.get("", response_model=List[UserOut], dependencies=[Depends(require_permission(Perm.STAFF_VIEW))])
async def list_staff(
    response: Response,
    role: Optional[str] = None,
    page: Page = Depends(page_params),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    q = select(User).where(User.tenant_id == tenant.id)
    if role:
        q = q.where(User.role == _parse_role(role))
    rows = await paginate(db, q.order_by(User.name, User.id), page, response)
    return [UserOut.model_validate(u) for (u,) in rows]

@staff_router.post("", response_model=UserOut, status_code=201, dependencies=[Depends(require_permission(Perm.STAFF_MANAGE))])
async def create_staff(
    body: UserCreate,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    data = body.model_dump(exclude={"password"})
    data["role"] = _parse_role(data.get("role"))
    user = User(
        tenant_id=tenant.id,
        hashed_password=hash_password(body.password),
        **data,
    )
    db.add(user)
    await db.flush()
    await db.refresh(user)
    return UserOut.model_validate(user)

@staff_router.put("/{user_id}", response_model=UserOut, dependencies=[Depends(require_permission(Perm.STAFF_MANAGE))])
async def update_staff(
    user_id: str,
    body: UserUpdate,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.id == user_id, User.tenant_id == tenant.id))
    user = result.scalar_one_or_none()
    if not user:
        raise not_found("Staff member")
    changes = body.model_dump(exclude_none=True)
    if "role" in changes:
        changes["role"] = _parse_role(changes["role"])
        if user.role == UserRole.admin and changes["role"] != UserRole.admin:
            if user.is_default_admin or await _admin_count(db, tenant.id) <= 1:
                raise HTTPException(status_code=400, detail="This is the firm's only or default admin. Make someone else admin first.")
    for k, v in changes.items():
        setattr(user, k, v)
    await db.flush()
    await db.refresh(user)
    return UserOut.model_validate(user)


@staff_router.put("/{user_id}/set-default-admin", response_model=UserOut, dependencies=[Depends(require_permission(Perm.STAFF_MANAGE))])
async def set_default_admin(
    user_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.id == user_id, User.tenant_id == tenant.id))
    user = result.scalar_one_or_none()
    if not user:
        raise not_found("Staff member")
    if user.role != UserRole.admin:
        raise HTTPException(status_code=400, detail="Only Admin-role users can be set as default admin.")
    # Clear existing default admin flag across all users in this tenant
    await db.execute(
        sa_update(User).where(User.tenant_id == tenant.id, User.is_default_admin == True).values(is_default_admin=False)
    )
    user.is_default_admin = True
    log_event(db, "update", "staff", user.id, user.name,
              changes={"is_default_admin": [False, True]}, tenant_id=tenant.id)
    await db.flush()
    await db.refresh(user)
    return UserOut.model_validate(user)


@staff_router.delete("/{user_id}", status_code=204, dependencies=[Depends(require_permission(Perm.STAFF_MANAGE))])
async def delete_staff(
    user_id: str,
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(User).where(User.id == user_id, User.tenant_id == tenant.id))
    user = result.scalar_one_or_none()
    if not user:
        raise not_found("Staff member")
    # Block deletion of default admin
    if user.is_default_admin:
        raise HTTPException(
            status_code=400,
            detail="Cannot delete the default admin account. Set another admin as default first.",
        )
    # Block deletion if this is the only Admin in the tenant
    if user.role == UserRole.admin:
        cnt_result = await db.execute(
            select(func.count(User.id)).where(User.tenant_id == tenant.id, User.role == UserRole.admin)
        )
        if cnt_result.scalar() <= 1:
            raise HTTPException(
                status_code=400,
                detail="Cannot delete the only admin account. Promote another user to Admin first.",
            )
    await db.delete(user)


# ─── Time Tracking ────────────────────────────────────────────────────────────

time_router = APIRouter(prefix="/time", tags=["Time Tracking"])

@time_router.get("", response_model=List[TimeEntryOut])
async def list_time_entries(
    response: Response,
    billable: Optional[bool] = None,
    billed: Optional[bool] = None,
    user_id: Optional[str] = None,
    case_id: Optional[str] = None,
    page: Page = Depends(page_params),
    current_user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    if has_permission(current_user, Perm.TIME_VIEW_ALL):
        pass
    elif has_permission(current_user, Perm.TIME_RECORD):
        user_id = current_user.id  # people who only record their own time see only their own
    else:
        raise HTTPException(status_code=403, detail=f"Your role ({current_user.role.value}) can't view time entries.")
    q = (select(TimeEntry, User.name, Client.name)
         .outerjoin(User, User.id == TimeEntry.user_id)
         .outerjoin(Case, Case.id == TimeEntry.case_id)
         .outerjoin(Client, Client.id == Case.client_id)
         .where(TimeEntry.tenant_id == tenant.id))
    if billable is not None:
        q = q.where(TimeEntry.is_billable == billable)
    if billed is not None:
        q = q.where(TimeEntry.is_billed == billed)
    if user_id:
        q = q.where(TimeEntry.user_id == user_id)
    if case_id:
        q = q.where(TimeEntry.case_id == case_id)
    rows = await paginate(db, q.order_by(TimeEntry.date.desc(), TimeEntry.id), page, response)
    out = []
    for entry, lawyer_name, client_name in rows:
        d = _time_out(entry)
        d.lawyer_name, d.client_name = lawyer_name, client_name
        out.append(d)
    return out


def _time_out(entry: TimeEntry) -> TimeEntryOut:
    d = TimeEntryOut.model_validate(entry)
    d.amount = line_amount(entry.hours, entry.rate)
    return d

@time_router.post("", response_model=TimeEntryOut, status_code=201, dependencies=[Depends(require_permission(Perm.TIME_RECORD))])
async def create_time_entry(
    body: TimeEntryCreate,
    current_user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    await check_references(db, tenant.id, body.model_dump())
    data = body.model_dump()
    if not data.get("date"):
        data["date"] = datetime.utcnow()
    entry = TimeEntry(tenant_id=tenant.id, user_id=current_user.id, **data)
    db.add(entry)
    await db.flush()
    await db.refresh(entry)
    return _time_out(entry)

@time_router.put("/{entry_id}", response_model=TimeEntryOut, dependencies=[Depends(require_permission(Perm.TIME_RECORD))])
async def update_time_entry(
    entry_id: str,
    body: TimeEntryUpdate,
    current_user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(TimeEntry).where(TimeEntry.id == entry_id, TimeEntry.tenant_id == tenant.id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise not_found("Time entry")
    if entry.user_id != current_user.id and not has_permission(current_user, Perm.TIME_MANAGE):
        raise HTTPException(status_code=403, detail="You can only change your own time entries.")
    for k, v in body.model_dump(exclude_none=True).items():
        setattr(entry, k, v)
    await db.flush()
    await db.refresh(entry)
    return _time_out(entry)

@time_router.delete("/{entry_id}", status_code=204, dependencies=[Depends(require_permission(Perm.TIME_RECORD))])
async def delete_time_entry(
    entry_id: str,
    current_user: User = Depends(get_current_user),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    result = await db.execute(select(TimeEntry).where(TimeEntry.id == entry_id, TimeEntry.tenant_id == tenant.id))
    entry = result.scalar_one_or_none()
    if not entry:
        raise not_found("Time entry")
    if entry.user_id != current_user.id and not has_permission(current_user, Perm.TIME_MANAGE):
        raise HTTPException(status_code=403, detail="You can only change your own time entries.")
    await db.delete(entry)
