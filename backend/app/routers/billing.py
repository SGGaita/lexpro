"""Fee notes (invoices), payments, voiding and PDF (issue #7).

Rules:
* Totals are computed here, never taken from the client: line = hours × rate,
  subtotal = Σ lines, VAT = subtotal × rate, total = subtotal + VAT (all to the cent).
* ``paid`` is the sum of payments; a payment can't exceed the balance.
* Status follows the money and the due date: Paid → (balance 0), Overdue (past due with
  a balance), Partial (something paid), Pending. Voided fee notes show "Void".
* Fee notes are never deleted. Voiding needs a reason and no payments on the note.
* Line items can be replaced only while nothing has been paid.
"""
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import StreamingResponse
from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.deps import get_current_tenant, get_current_user
from app.auth.permissions import Perm, require_permission
from app.database import get_db
from app.models import Client, Invoice, InvoiceItem, InvoiceStatus, Payment, Tenant, User
from app.money import CENT, line_amount
from app.pagination import Page, page_params, paginate
from app.schemas import (
    InvoiceCreate,
    InvoiceOut,
    InvoiceUpdate,
    PaymentCreate,
    VoidRequest,
)
from app.tenancy import check_references

router = APIRouter(prefix="/billing", tags=["Billing"])

VIEW = [Depends(require_permission(Perm.BILLING_VIEW))]
CREATE = [Depends(require_permission(Perm.BILLING_CREATE))]
EDIT = [Depends(require_permission(Perm.BILLING_EDIT))]

STATUS_FILTERS = ("Pending", "Partial", "Paid", "Overdue", "Void", "Unpaid")


@dataclass
class Line:
    case_id: Optional[str]
    description: Optional[str]
    hours: float
    rate: Decimal


# ─── Rules ────────────────────────────────────────────────────────────────────

def apply_items(invoice: Invoice, items, vat_rate: Decimal) -> None:
    """Replace line items and recompute subtotal, VAT and total."""
    invoice.items.clear()
    subtotal = Decimal("0.00")
    for item in items:
        amount = line_amount(item.hours, item.rate)
        subtotal += amount
        invoice.items.append(InvoiceItem(case_id=item.case_id, description=item.description,
                                         hours=item.hours, rate=item.rate, amount=amount))
    invoice.vat_rate = Decimal(vat_rate).quantize(CENT)
    invoice.subtotal = subtotal
    invoice.vat_amount = (subtotal * invoice.vat_rate / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    invoice.amount = subtotal + invoice.vat_amount


def derive_status(invoice: Invoice, now: Optional[datetime] = None) -> InvoiceStatus:
    now = now or datetime.utcnow()
    paid, total = invoice.paid or Decimal("0"), invoice.amount or Decimal("0")
    if total > 0 and paid >= total:
        return InvoiceStatus.paid
    if invoice.due and invoice.due < now:
        return InvoiceStatus.overdue
    if paid > 0:
        return InvoiceStatus.partial
    return InvoiceStatus.pending


async def refresh_overdue(db: AsyncSession, tenant_id: str) -> None:
    """Move unpaid fee notes past their due date to Overdue (one statement)."""
    await db.execute(
        update(Invoice)
        .where(Invoice.tenant_id == tenant_id, Invoice.voided_at.is_(None),
               Invoice.due < datetime.utcnow(), Invoice.paid < Invoice.amount,
               Invoice.status != InvoiceStatus.overdue)
        .values(status=InvoiceStatus.overdue)
        .execution_options(synchronize_session=False)
    )


async def next_number(db: AsyncSession, tenant_id: str, year: int) -> str:
    prefix = f"FN-{year}-"
    count = await db.scalar(select(func.count(Invoice.id)).where(
        Invoice.tenant_id == tenant_id, Invoice.number.like(f"{prefix}%")))
    n = (count or 0) + 1
    while await db.scalar(select(Invoice.id).where(Invoice.tenant_id == tenant_id,
                                                   Invoice.number == f"{prefix}{n:04d}")):
        n += 1
    return f"{prefix}{n:04d}"


async def _load(db: AsyncSession, tenant_id: str, invoice_id: str) -> Invoice:
    inv = (await db.execute(
        select(Invoice).where(Invoice.id == invoice_id, Invoice.tenant_id == tenant_id)
        .options(selectinload(Invoice.items), selectinload(Invoice.payments))
    )).scalar_one_or_none()
    if not inv:
        raise HTTPException(404, detail="Fee note not found")
    return inv


async def _out(db: AsyncSession, inv: Invoice) -> InvoiceOut:
    d = InvoiceOut.model_validate(inv)
    if inv.client_id:
        d.client_name = await db.scalar(select(Client.name).where(Client.id == inv.client_id))
    names = {}
    ids = {p.recorded_by_id for p in inv.payments if p.recorded_by_id}
    if ids:
        names = dict((await db.execute(select(User.id, User.name).where(User.id.in_(ids)))).all())
    for p in d.payments:
        p.recorded_by = names.get(p.recorded_by_id)
    if inv.voided_at:
        d.status = "Void"
    return d


def _not_void(inv: Invoice) -> None:
    if inv.voided_at:
        raise HTTPException(409, detail="This fee note has been voided.")


# ─── Fee notes ────────────────────────────────────────────────────────────────

@router.get("", response_model=List[InvoiceOut], dependencies=VIEW)
async def list_invoices(
    response: Response,
    status: Optional[str] = None,
    client_id: Optional[str] = None,
    search: Optional[str] = None,
    page: Page = Depends(page_params),
    tenant: Tenant = Depends(get_current_tenant),
    db: AsyncSession = Depends(get_db),
):
    if status and status not in STATUS_FILTERS:
        raise HTTPException(422, detail=f"status must be one of {', '.join(STATUS_FILTERS)}")
    await refresh_overdue(db, tenant.id)
    q = (select(Invoice, Client.name)
         .outerjoin(Client, Client.id == Invoice.client_id)
         .where(Invoice.tenant_id == tenant.id)
         .options(selectinload(Invoice.items), selectinload(Invoice.payments)))
    if status == "Void":
        q = q.where(Invoice.voided_at.isnot(None))
    elif status == "Unpaid":
        q = q.where(Invoice.voided_at.is_(None), Invoice.paid < Invoice.amount)
    elif status:
        q = q.where(Invoice.voided_at.is_(None), Invoice.status == InvoiceStatus(status))
    if client_id:
        q = q.where(Invoice.client_id == client_id)
    if search:
        q = q.where(or_(Invoice.number.ilike(f"%{search}%"), Client.name.ilike(f"%{search}%")))
    rows = await paginate(db, q.order_by(Invoice.issued.desc(), Invoice.number.desc()), page, response)
    out = []
    for inv, client_name in rows:
        d = InvoiceOut.model_validate(inv)
        d.client_name = client_name
        if inv.voided_at:
            d.status = "Void"
        out.append(d)
    return out


@router.get("/summary", dependencies=VIEW)
async def billing_summary(tenant: Tenant = Depends(get_current_tenant), db: AsyncSession = Depends(get_db)):
    """Firm-wide totals for the billing header (voided fee notes excluded)."""
    await refresh_overdue(db, tenant.id)
    live = and_(Invoice.tenant_id == tenant.id, Invoice.voided_at.is_(None))
    billed, collected, overdue_count, overdue_amount = (await db.execute(
        select(func.coalesce(func.sum(Invoice.amount), 0), func.coalesce(func.sum(Invoice.paid), 0),
               func.count(Invoice.id).filter(Invoice.status == InvoiceStatus.overdue),
               func.coalesce(func.sum(Invoice.amount - Invoice.paid).filter(Invoice.status == InvoiceStatus.overdue), 0))
        .where(live)
    )).one()
    return {
        "billed": float(billed), "collected": float(collected), "outstanding": float(billed - collected),
        "overdue_count": overdue_count, "overdue_amount": float(overdue_amount),
        "collection_rate": round(float(collected) / float(billed) * 100, 1) if billed else 0.0,
    }


@router.get("/{invoice_id}", response_model=InvoiceOut, dependencies=VIEW)
async def get_invoice(invoice_id: str, tenant: Tenant = Depends(get_current_tenant), db: AsyncSession = Depends(get_db)):
    await refresh_overdue(db, tenant.id)
    return await _out(db, await _load(db, tenant.id, invoice_id))


@router.post("", response_model=InvoiceOut, status_code=201, dependencies=CREATE)
async def create_invoice(body: InvoiceCreate, tenant: Tenant = Depends(get_current_tenant),
                         db: AsyncSession = Depends(get_db)):
    await check_references(db, tenant.id, {"client_id": body.client_id})
    for item in body.items:
        await check_references(db, tenant.id, {"case_id": item.case_id})
    issued = body.issued or datetime.utcnow()
    number = (body.number or "").strip() or await next_number(db, tenant.id, issued.year)
    if await db.scalar(select(Invoice.id).where(Invoice.tenant_id == tenant.id, Invoice.number == number)):
        raise HTTPException(409, detail=f"Fee note number {number} is already used.")
    inv = Invoice(tenant_id=tenant.id, client_id=body.client_id, number=number, issued=issued,
                  due=body.due, notes=body.notes, paid=Decimal("0.00"), items=[], payments=[])
    apply_items(inv, body.items, body.vat_rate)
    inv.status = derive_status(inv)
    db.add(inv)
    await db.flush()
    return await _out(db, await _load(db, tenant.id, inv.id))


@router.put("/{invoice_id}", response_model=InvoiceOut, dependencies=EDIT)
async def update_invoice(invoice_id: str, body: InvoiceUpdate, tenant: Tenant = Depends(get_current_tenant),
                         db: AsyncSession = Depends(get_db)):
    inv = await _load(db, tenant.id, invoice_id)
    _not_void(inv)
    changes = body.model_dump(exclude_unset=True)
    if "client_id" in changes:
        await check_references(db, tenant.id, {"client_id": body.client_id})
        inv.client_id = body.client_id
    if "due" in changes:
        inv.due = body.due
    if "notes" in changes:
        inv.notes = body.notes
    if body.items is not None or body.vat_rate is not None:
        if inv.paid > 0:
            raise HTTPException(409, detail="Amounts can't change after a payment. Void this fee note and raise a new one.")
        for item in body.items or []:
            await check_references(db, tenant.id, {"case_id": item.case_id})
        items = body.items if body.items is not None else inv.items
        # Copy first: apply_items clears inv.items, which may be the source list.
        lines = [Line(i.case_id, i.description, i.hours, i.rate) for i in items]
        apply_items(inv, lines, body.vat_rate if body.vat_rate is not None else inv.vat_rate)
    inv.status = derive_status(inv)
    await db.flush()
    return await _out(db, await _load(db, tenant.id, inv.id))


@router.post("/{invoice_id}/void", response_model=InvoiceOut, dependencies=EDIT)
async def void_invoice(invoice_id: str, body: VoidRequest, user: User = Depends(get_current_user),
                       tenant: Tenant = Depends(get_current_tenant), db: AsyncSession = Depends(get_db)):
    inv = await _load(db, tenant.id, invoice_id)
    _not_void(inv)
    if inv.paid > 0:
        raise HTTPException(409, detail="Remove the payments on this fee note before voiding it.")
    inv.voided_at, inv.void_reason, inv.voided_by_id = datetime.utcnow(), body.reason.strip(), user.id
    await db.flush()
    return await _out(db, inv)


# ─── Payments ─────────────────────────────────────────────────────────────────

async def _recompute_paid(db: AsyncSession, inv: Invoice) -> None:
    await db.flush()
    inv.paid = await db.scalar(select(func.coalesce(func.sum(Payment.amount), 0))
                               .where(Payment.invoice_id == inv.id)) or Decimal("0.00")
    inv.status = derive_status(inv)
    await db.flush()


@router.post("/{invoice_id}/payments", response_model=InvoiceOut, status_code=201, dependencies=EDIT)
async def record_payment(invoice_id: str, body: PaymentCreate, user: User = Depends(get_current_user),
                         tenant: Tenant = Depends(get_current_tenant), db: AsyncSession = Depends(get_db)):
    inv = await _load(db, tenant.id, invoice_id)
    _not_void(inv)
    balance = inv.amount - inv.paid
    if body.amount > balance:
        raise HTTPException(422, detail=f"Payment is more than the balance due (KES {balance:,.2f}).")
    db.add(Payment(tenant_id=tenant.id, invoice_id=inv.id, amount=body.amount, method=body.method,
                   reference=(body.reference or "").strip() or None, paid_on=body.paid_on or datetime.utcnow(),
                   notes=body.notes, recorded_by_id=user.id))
    await _recompute_paid(db, inv)
    db.expire(inv, ["payments"])
    return await _out(db, await _load(db, tenant.id, inv.id))


@router.delete("/{invoice_id}/payments/{payment_id}", response_model=InvoiceOut, dependencies=EDIT)
async def remove_payment(invoice_id: str, payment_id: str, tenant: Tenant = Depends(get_current_tenant),
                         db: AsyncSession = Depends(get_db)):
    """Take off a payment recorded in error. The audit log keeps what was removed."""
    inv = await _load(db, tenant.id, invoice_id)
    _not_void(inv)
    payment = next((p for p in inv.payments if p.id == payment_id), None)
    if not payment:
        raise HTTPException(404, detail="Payment not found")
    await db.delete(payment)
    await _recompute_paid(db, inv)
    db.expire(inv, ["payments"])
    return await _out(db, await _load(db, tenant.id, inv.id))


# ─── PDF ──────────────────────────────────────────────────────────────────────

@router.get("/{invoice_id}/pdf", dependencies=VIEW)
async def fee_note_pdf(invoice_id: str, tenant: Tenant = Depends(get_current_tenant), db: AsyncSession = Depends(get_db)):
    from app.pdf import render_fee_note

    inv = await _load(db, tenant.id, invoice_id)
    client = await db.get(Client, inv.client_id) if inv.client_id else None
    data = render_fee_note(tenant, inv, client, await _out(db, inv))
    safe = "".join(ch if ch.isalnum() or ch in "-_" else "-" for ch in inv.number)
    return StreamingResponse(iter([data]), media_type="application/pdf",
                             headers={"Content-Disposition": f'inline; filename="fee-note-{safe}.pdf"'})
