import enum
import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy import Enum as SAEnum
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base

# Kenya shillings (and other currencies) to the cent. Never Float for money.
Money = Numeric(14, 2)


def gen_uuid() -> str:
    return str(uuid.uuid4())


# Reusable column helpers
def uuid_pk():
    """Primary key UUID column — stored as native PG UUID, Python sees str."""
    return mapped_column(UUID(as_uuid=False), primary_key=True, default=gen_uuid)


def uuid_fk(target: str, *, nullable: bool = False, ondelete: str = "CASCADE"):
    """Foreign key UUID column pointing to *target* (e.g. 'tenants.id')."""
    return mapped_column(UUID(as_uuid=False), ForeignKey(target, ondelete=ondelete), nullable=nullable)


# ─── Enums ────────────────────────────────────────────────────────────────────

class TenantPlan(str, enum.Enum):
    starter = "Starter"
    professional = "Professional"
    enterprise = "Enterprise"

class StorageProvider(str, enum.Enum):
    lexpro_managed = "lexpro_managed"
    cloudflare_r2  = "cloudflare_r2"
    aws_s3         = "aws_s3"
    azure_blob     = "azure_blob"

class UserRole(str, enum.Enum):
    admin = "Admin"
    senior_partner = "Senior Partner"
    partner = "Partner"
    associate = "Associate"
    junior_associate = "Junior Associate"
    paralegal = "Paralegal"
    accounts = "Accounts"
    compliance = "Compliance"

class CaseStatus(str, enum.Enum):
    active = "Active"
    pending = "Pending"
    closed = "Closed"

class CasePriority(str, enum.Enum):
    critical = "Critical"
    high = "High"
    medium = "Medium"
    low = "Low"

class InvoiceStatus(str, enum.Enum):
    pending = "Pending"
    paid = "Paid"
    overdue = "Overdue"
    partial = "Partial"

class DocumentType(str, enum.Enum):
    court_filing = "Court Filing"
    contract = "Contract"
    evidence = "Evidence"
    legal_instrument = "Legal Instrument"
    report = "Report"
    correspondence = "Correspondence"

class EventType(str, enum.Enum):
    court_hearing = "Court Hearing"
    pre_trial = "Pre-Trial Conference"
    deadline = "Deadline"
    regulatory = "Regulatory Meeting"
    client_meeting = "Client Meeting"

class ClientType(str, enum.Enum):
    corporate = "Corporate"
    individual = "Individual"
    government = "Government"

class KYCStatus(str, enum.Enum):
    pending  = "Pending"
    verified = "Verified"
    rejected = "Rejected"
    expired  = "Expired"


# ─── Tenant ───────────────────────────────────────────────────────────────────

class Tenant(Base):
    __tablename__ = "tenants"

    id: Mapped[str] = uuid_pk()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    specialty: Mapped[str] = mapped_column(String(200), nullable=True)
    logo: Mapped[str] = mapped_column(String(10), nullable=True)
    color: Mapped[str] = mapped_column(String(10), default="#D4A843")
    plan: Mapped[TenantPlan] = mapped_column(SAEnum(TenantPlan), default=TenantPlan.professional)
    established: Mapped[str] = mapped_column(String(10), nullable=True)
    location: Mapped[str] = mapped_column(String(200), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    onboarding_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    storage_provider: Mapped[StorageProvider] = mapped_column(SAEnum(StorageProvider), default=StorageProvider.lexpro_managed)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    users: Mapped[list["User"]] = relationship("User", back_populates="tenant", cascade="all, delete-orphan")
    storage_config: Mapped[list["StorageConfig"]] = relationship("StorageConfig", back_populates="tenant", cascade="all, delete-orphan", uselist=False)
    clients: Mapped[list["Client"]] = relationship("Client", back_populates="tenant", cascade="all, delete-orphan")
    cases: Mapped[list["Case"]] = relationship("Case", back_populates="tenant", cascade="all, delete-orphan")
    invoices: Mapped[list["Invoice"]] = relationship("Invoice", back_populates="tenant", cascade="all, delete-orphan")
    documents: Mapped[list["Document"]] = relationship("Document", back_populates="tenant", cascade="all, delete-orphan")
    events: Mapped[list["CalendarEvent"]] = relationship("CalendarEvent", back_populates="tenant", cascade="all, delete-orphan")
    time_entries: Mapped[list["TimeEntry"]] = relationship("TimeEntry", back_populates="tenant", cascade="all, delete-orphan")


# ─── User / Staff ─────────────────────────────────────────────────────────────

class User(Base):
    __tablename__ = "users"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = uuid_fk("tenants.id", nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str] = mapped_column(String(255), nullable=False)
    phone: Mapped[str] = mapped_column(String(50), nullable=True)
    hashed_password: Mapped[str] = mapped_column(String(500), nullable=False)
    role: Mapped[UserRole] = mapped_column(SAEnum(UserRole), default=UserRole.associate)
    specialty: Mapped[str] = mapped_column(String(200), nullable=True)
    avatar: Mapped[str] = mapped_column(String(10), nullable=True)
    billable_rate: Mapped[Decimal] = mapped_column(Money, default=Decimal("10000.00"))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    is_default_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    status: Mapped[str] = mapped_column(String(50), default="Active")
    joined: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    __table_args__ = (UniqueConstraint("tenant_id", "email", name="uq_user_tenant_email"),)

    # Relationships
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="users")
    assigned_cases: Mapped[list["Case"]] = relationship("Case", back_populates="assigned_user", foreign_keys="Case.assigned_user_id")
    time_entries: Mapped[list["TimeEntry"]] = relationship("TimeEntry", back_populates="user")


# ─── Auth: sessions, second factor, login throttle ────────────────────────────

class RefreshToken(Base):
    """One row per issued refresh token. Only a SHA-256 hash of the token is stored.

    Tokens rotate on every use; all tokens from one login share a ``family_id`` so that
    re-use of an already-rotated token (a sign of theft) can revoke the whole family.
    """
    __tablename__ = "refresh_tokens"

    id: Mapped[str] = uuid_pk()
    user_id: Mapped[str] = uuid_fk("users.id", nullable=False)
    tenant_id: Mapped[str] = uuid_fk("tenants.id", nullable=False)
    family_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    mfa_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    revoked_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    user_agent: Mapped[str] = mapped_column(String(300), nullable=True)
    ip_address: Mapped[str] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class UserMFA(Base):
    """TOTP second factor for a user. ``enabled_at`` is null while enrolment is pending."""
    __tablename__ = "user_mfa"

    user_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    secret_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    recovery_codes: Mapped[str] = mapped_column(Text, nullable=True)   # JSON list of SHA-256 hashes
    last_used_step: Mapped[int] = mapped_column(BigInteger, nullable=True)  # blocks code replay
    enabled_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)


class AuthThrottle(Base):
    """Failed-login counters. Kept in Postgres because serverless instances share no memory."""
    __tablename__ = "auth_throttle"

    key: Mapped[str] = mapped_column(String(320), primary_key=True)  # "ip:<ip>" or "acct:<email>|<ip>"
    failures: Mapped[int] = mapped_column(Integer, default=0)
    window_start: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    locked_until: Mapped[datetime] = mapped_column(DateTime, nullable=True)


# ─── Client ───────────────────────────────────────────────────────────────────

class Client(Base):
    __tablename__ = "clients"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = uuid_fk("tenants.id", nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    type: Mapped[str] = mapped_column(String(100), default="Individual")   # free text, not enum
    contact: Mapped[str] = mapped_column(String(200), nullable=True)
    email: Mapped[str] = mapped_column(String(255), nullable=True)
    phone: Mapped[str] = mapped_column(String(50), nullable=True)
    industry: Mapped[str] = mapped_column(Text, nullable=True)             # comma-separated, multiple
    address: Mapped[str] = mapped_column(Text, nullable=True)              # physical address
    country: Mapped[str] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(50), default="Active")
    since: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="clients")
    cases: Mapped[list["Case"]] = relationship("Case", back_populates="client")
    invoices: Mapped[list["Invoice"]] = relationship("Invoice", back_populates="client")
    kyc: Mapped["ClientKYC"] = relationship("ClientKYC", back_populates="client", uselist=False, cascade="all, delete-orphan")


# ─── Case ─────────────────────────────────────────────────────────────────────

class Case(Base):
    __tablename__ = "cases"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = uuid_fk("tenants.id", nullable=False)
    client_id: Mapped[str] = uuid_fk("clients.id", nullable=True, ondelete="SET NULL")
    assigned_user_id: Mapped[str] = uuid_fk("users.id", nullable=True, ondelete="SET NULL")

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    case_no: Mapped[str] = mapped_column(String(100), nullable=True)
    type: Mapped[str] = mapped_column(String(100), nullable=True)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    court: Mapped[str] = mapped_column(String(200), nullable=True)
    status: Mapped[CaseStatus] = mapped_column(SAEnum(CaseStatus), default=CaseStatus.active)
    priority: Mapped[CasePriority] = mapped_column(SAEnum(CasePriority), default=CasePriority.medium)
    fee: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    filed: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    next_hearing: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    outcome: Mapped[str] = mapped_column(Text, nullable=True)
    opposing_party: Mapped[str] = mapped_column(String(300), nullable=True)
    opposing_counsel: Mapped[str] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="cases")
    client: Mapped["Client"] = relationship("Client", back_populates="cases")
    assigned_user: Mapped["User"] = relationship("User", back_populates="assigned_cases", foreign_keys=[assigned_user_id])
    documents: Mapped[list["Document"]] = relationship("Document", back_populates="case")
    events: Mapped[list["CalendarEvent"]] = relationship("CalendarEvent", back_populates="case")
    time_entries: Mapped[list["TimeEntry"]] = relationship("TimeEntry", back_populates="case")
    invoice_items: Mapped[list["InvoiceItem"]] = relationship("InvoiceItem", back_populates="case")


# ─── Invoice ──────────────────────────────────────────────────────────────────

class Invoice(Base):
    __tablename__ = "invoices"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = uuid_fk("tenants.id", nullable=False)
    client_id: Mapped[str] = uuid_fk("clients.id", nullable=True, ondelete="SET NULL")

    number: Mapped[str] = mapped_column(String(100), nullable=False)
    subtotal: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"), server_default="0")
    vat_rate: Mapped[Decimal] = mapped_column(Numeric(5, 2), default=Decimal("0.00"), server_default="0")
    vat_amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"), server_default="0")
    amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))   # total incl. VAT
    paid: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))     # sum of payments
    status: Mapped[InvoiceStatus] = mapped_column(SAEnum(InvoiceStatus), default=InvoiceStatus.pending)
    # Fee notes are never deleted: they're voided with a reason and kept.
    voided_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    void_reason: Mapped[str] = mapped_column(Text, nullable=True)
    voided_by_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("users.id", ondelete="SET NULL", name="fk_invoices_voided_by"), nullable=True)
    issued: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    due: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="invoices")
    client: Mapped["Client"] = relationship("Client", back_populates="invoices")
    items: Mapped[list["InvoiceItem"]] = relationship("InvoiceItem", back_populates="invoice", cascade="all, delete-orphan")
    payments: Mapped[list["Payment"]] = relationship("Payment", back_populates="invoice", order_by="Payment.paid_on")


class InvoiceItem(Base):
    __tablename__ = "invoice_items"

    id: Mapped[str] = uuid_pk()
    invoice_id: Mapped[str] = uuid_fk("invoices.id", nullable=False)
    case_id: Mapped[str] = uuid_fk("cases.id", nullable=True, ondelete="SET NULL")

    description: Mapped[str] = mapped_column(String(500), nullable=True)
    hours: Mapped[float] = mapped_column(Float, default=0.0)
    rate: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))
    amount: Mapped[Decimal] = mapped_column(Money, default=Decimal("0.00"))

    # Relationships
    invoice: Mapped["Invoice"] = relationship("Invoice", back_populates="items")
    case: Mapped["Case"] = relationship("Case", back_populates="invoice_items")


class Payment(Base):
    """Money received against a fee note. The invoice's ``paid`` is the sum of these."""
    __tablename__ = "payments"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = uuid_fk("tenants.id", nullable=False)
    invoice_id: Mapped[str] = uuid_fk("invoices.id", nullable=False)
    amount: Mapped[Decimal] = mapped_column(Money, nullable=False)
    method: Mapped[str] = mapped_column(String(30), nullable=False)   # M-Pesa, Bank transfer, Cheque, Cash, Card, Other
    reference: Mapped[str] = mapped_column(String(120), nullable=True)
    paid_on: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    notes: Mapped[str] = mapped_column(Text, nullable=True)
    recorded_by_id: Mapped[str] = uuid_fk("users.id", nullable=True, ondelete="SET NULL")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    invoice: Mapped["Invoice"] = relationship("Invoice", back_populates="payments")

    __table_args__ = (Index("ix_payments_invoice", "invoice_id"),)


# ─── Document ─────────────────────────────────────────────────────────────────

class Document(Base):
    __tablename__ = "documents"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = uuid_fk("tenants.id", nullable=False)
    case_id: Mapped[str] = uuid_fk("cases.id", nullable=True, ondelete="SET NULL")
    uploaded_by_id: Mapped[str] = uuid_fk("users.id", nullable=True, ondelete="SET NULL")

    name: Mapped[str] = mapped_column(String(500), nullable=False)
    type: Mapped[DocumentType] = mapped_column(SAEnum(DocumentType), default=DocumentType.correspondence)
    size: Mapped[str] = mapped_column(String(50), nullable=True)
    file_path: Mapped[str] = mapped_column(String(1000), nullable=True)
    tags: Mapped[str] = mapped_column(String(500), default="")  # comma-separated
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="documents")
    case: Mapped["Case"] = relationship("Case", back_populates="documents")


# ─── Calendar Event ───────────────────────────────────────────────────────────

class CalendarEvent(Base):
    __tablename__ = "calendar_events"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = uuid_fk("tenants.id", nullable=False)
    case_id: Mapped[str] = uuid_fk("cases.id", nullable=True, ondelete="SET NULL")
    lawyer_id: Mapped[str] = uuid_fk("users.id", nullable=True, ondelete="SET NULL")

    title: Mapped[str] = mapped_column(String(500), nullable=False)
    date: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    time: Mapped[str] = mapped_column(String(20), nullable=True)
    type: Mapped[EventType] = mapped_column(SAEnum(EventType), default=EventType.court_hearing)
    court: Mapped[str] = mapped_column(String(300), nullable=True)
    notes: Mapped[str] = mapped_column(Text, nullable=True)
    priority: Mapped[CasePriority] = mapped_column(SAEnum(CasePriority), default=CasePriority.medium)
    google_event_id: Mapped[str] = mapped_column(String(500), nullable=True)  # tracks synced Google event
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="events")
    case: Mapped["Case"] = relationship("Case", back_populates="events")


# ─── Time Entry ───────────────────────────────────────────────────────────────

class TimeEntry(Base):
    __tablename__ = "time_entries"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = uuid_fk("tenants.id", nullable=False)
    user_id: Mapped[str] = uuid_fk("users.id", nullable=True, ondelete="SET NULL")
    case_id: Mapped[str] = uuid_fk("cases.id", nullable=True, ondelete="SET NULL")

    date: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    description: Mapped[str] = mapped_column(Text, nullable=True)
    hours: Mapped[float] = mapped_column(Float, nullable=False)
    rate: Mapped[Decimal] = mapped_column(Money, nullable=False)
    is_billable: Mapped[bool] = mapped_column(Boolean, default=True)
    is_billed: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="time_entries")
    user: Mapped["User"] = relationship("User", back_populates="time_entries")
    case: Mapped["Case"] = relationship("Case", back_populates="time_entries")


# ─── Google Calendar Token ────────────────────────────────────────────────────

class GoogleCalendarToken(Base):
    __tablename__ = "google_calendar_tokens"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True)
    access_token: Mapped[str] = mapped_column(Text, nullable=False)
    refresh_token: Mapped[str] = mapped_column(Text, nullable=False)
    token_expiry: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    calendar_id: Mapped[str] = mapped_column(String(300), default="primary")
    calendar_name: Mapped[str] = mapped_column(String(300), nullable=True)
    last_sync: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    tenant: Mapped["Tenant"] = relationship("Tenant")


# ─── Client KYC ──────────────────────────────────────────────────────────────

class ClientKYC(Base):
    __tablename__ = "client_kyc"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = uuid_fk("tenants.id", nullable=False)
    client_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("clients.id", ondelete="CASCADE"), nullable=False, unique=True)

    # Identity fields
    id_type: Mapped[str] = mapped_column(String(100), nullable=True)      # National ID / Passport / PIN etc.
    id_number: Mapped[str] = mapped_column(String(200), nullable=True)
    dob: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    nationality: Mapped[str] = mapped_column(String(100), nullable=True)
    occupation: Mapped[str] = mapped_column(String(200), nullable=True)

    # Risk fields
    pep: Mapped[bool] = mapped_column(Boolean, default=False)             # Politically Exposed Person
    source_of_funds: Mapped[str] = mapped_column(Text, nullable=True)
    risk_rating: Mapped[str] = mapped_column(String(20), default="Low")   # Low / Medium / High

    # Verification
    status: Mapped[KYCStatus] = mapped_column(SAEnum(KYCStatus), default=KYCStatus.pending)
    verified_by_id: Mapped[str] = uuid_fk("users.id", nullable=True, ondelete="SET NULL")
    verified_at: Mapped[datetime] = mapped_column(DateTime, nullable=True)
    expiry_date: Mapped[datetime] = mapped_column(DateTime, nullable=True) # when KYC should be renewed
    notes: Mapped[str] = mapped_column(Text, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    client: Mapped["Client"] = relationship("Client", back_populates="kyc")
    verified_by: Mapped["User"] = relationship("User", foreign_keys=[verified_by_id])


# ─── Storage Config ───────────────────────────────────────────────────────────

class StorageConfig(Base):
    __tablename__ = "storage_configs"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), ForeignKey("tenants.id", ondelete="CASCADE"), nullable=False, unique=True)
    provider: Mapped[StorageProvider] = mapped_column(SAEnum(StorageProvider), nullable=False, default=StorageProvider.lexpro_managed)
    bucket_name: Mapped[str] = mapped_column(String(200), nullable=True)
    account_id: Mapped[str] = mapped_column(String(200), nullable=True)
    access_key_id: Mapped[str] = mapped_column(String(500), nullable=True)
    secret_access_key: Mapped[str] = mapped_column(String(1000), nullable=True)  # Fernet-encrypted
    region: Mapped[str] = mapped_column(String(100), nullable=True)
    endpoint_url: Mapped[str] = mapped_column(String(500), nullable=True)
    is_verified: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    # Relationships
    tenant: Mapped["Tenant"] = relationship("Tenant", back_populates="storage_config")


# ─── Audit log ────────────────────────────────────────────────────────────────

class AuditEvent(Base):
    """Append-only record of who did what to which record (issue #5).

    No foreign keys on purpose: events must outlive the rows, users and firms they
    describe. A database trigger rejects UPDATE and DELETE on this table.
    """
    __tablename__ = "audit_events"

    id: Mapped[str] = uuid_pk()
    tenant_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=False)
    user_id: Mapped[str] = mapped_column(UUID(as_uuid=False), nullable=True)
    user_name: Mapped[str] = mapped_column(String(200), nullable=True)   # as it was at the time
    action: Mapped[str] = mapped_column(String(20), nullable=False)      # create|update|delete|view|download
    entity_type: Mapped[str] = mapped_column(String(50), nullable=False)
    entity_id: Mapped[str] = mapped_column(String(64), nullable=True)
    entity_label: Mapped[str] = mapped_column(String(300), nullable=True)
    changes: Mapped[dict] = mapped_column(JSONB, nullable=True)          # {field: [before, after]}
    ip_address: Mapped[str] = mapped_column(String(64), nullable=True)
    user_agent: Mapped[str] = mapped_column(String(300), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    __table_args__ = (
        Index("ix_audit_events_tenant_created", "tenant_id", "created_at"),
        Index("ix_audit_events_tenant_entity", "tenant_id", "entity_type", "entity_id"),
        Index("ix_audit_events_tenant_user", "tenant_id", "user_id"),
    )
