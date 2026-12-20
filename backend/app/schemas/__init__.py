from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, List, Literal, Optional

from pydantic import BaseModel, BeforeValidator, Field, PlainSerializer, computed_field, field_validator

from app.models import CasePriority, CaseStatus, DocumentType, EventType

CENT = Decimal("0.01")


def _to_money(v):
    if v is None or isinstance(v, Decimal) and v == v.quantize(CENT):
        return v
    return Decimal(str(v)).quantize(CENT, rounding=ROUND_HALF_UP)


# Exact to the cent inside the app; a plain JSON number on the wire so clients keep working.
Money = Annotated[Decimal, BeforeValidator(_to_money), PlainSerializer(float, return_type=float, when_used="json")]


def _to_naive_utc(v):
    """Strip timezone info — DB columns are TIMESTAMP WITHOUT TIME ZONE."""
    if v is None:
        return v
    if isinstance(v, datetime) and v.tzinfo is not None:
        return v.astimezone(timezone.utc).replace(tzinfo=None)
    return v


# ─── Auth ─────────────────────────────────────────────────────────────────────

class LoginRequest(BaseModel):
    email: str
    password: str
    tenant_id: Optional[str] = None  # set after the firm picker when an email is in several firms


# ─── Tenant ───────────────────────────────────────────────────────────────────

class TenantOut(BaseModel):
    id: str
    name: str
    specialty: Optional[str]
    logo: Optional[str]
    color: str
    plan: str
    established: Optional[str]
    location: Optional[str]

    model_config = {"from_attributes": True}


class TenantCreate(BaseModel):
    name: str
    specialty: Optional[str] = None
    logo: Optional[str] = None
    color: str = "#D4A843"
    plan: str = "Professional"
    established: Optional[str] = None
    location: Optional[str] = None


# ─── User / Staff ─────────────────────────────────────────────────────────────

class UserOut(BaseModel):
    id: str
    tenant_id: str
    name: str
    email: str
    phone: Optional[str]
    role: str
    specialty: Optional[str]
    avatar: Optional[str]
    billable_rate: Money
    status: str
    is_active: bool
    is_default_admin: bool = False
    joined: datetime

    model_config = {"from_attributes": True}

    @field_validator("role", mode="before")
    @classmethod
    def extract_role(cls, v):
        return v.value if hasattr(v, "value") else v

    @computed_field
    @property
    def permissions(self) -> list[str]:
        from app.auth.permissions import permissions_for
        from app.models import UserRole
        try:
            role = UserRole(self.role)
        except ValueError:
            return []
        return sorted(p.value for p in permissions_for(role))


class UserCreate(BaseModel):
    name: str
    email: str
    password: str = Field(min_length=10, max_length=128, description="At least 10 characters")
    phone: Optional[str] = None
    role: str = "Associate"
    specialty: Optional[str] = None
    avatar: Optional[str] = None
    billable_rate: Money = Decimal("10000.00")

class UserUpdate(BaseModel):
    name: Optional[str] = None
    phone: Optional[str] = None
    role: Optional[str] = None
    specialty: Optional[str] = None
    billable_rate: Optional[Money] = None
    status: Optional[str] = None


# ─── Client ───────────────────────────────────────────────────────────────────

class ClientOut(BaseModel):
    id: str
    tenant_id: str
    name: str
    type: str
    contact: Optional[str]
    email: Optional[str]
    phone: Optional[str]
    industry: Optional[str]
    address: Optional[str] = None
    country: Optional[str] = None
    status: str
    since: datetime
    total_billed: Optional[Money] = Decimal("0.00")
    case_count: Optional[int] = 0

    model_config = {"from_attributes": True}


class ClientCreate(BaseModel):
    name: str
    type: str = "Individual"
    contact: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    industry: Optional[str] = None
    address: Optional[str] = None
    country: Optional[str] = None

class ClientUpdate(BaseModel):
    name: Optional[str] = None
    type: Optional[str] = None
    contact: Optional[str] = None
    email: Optional[str] = None
    phone: Optional[str] = None
    industry: Optional[str] = None
    address: Optional[str] = None
    country: Optional[str] = None
    status: Optional[str] = None


# ─── Case ─────────────────────────────────────────────────────────────────────

class CaseOut(BaseModel):
    id: str
    tenant_id: str
    client_id: Optional[str]
    assigned_user_id: Optional[str]
    title: str
    case_no: Optional[str]
    type: Optional[str]
    description: Optional[str]
    court: Optional[str]
    status: str
    priority: str
    fee: Money
    filed: datetime
    next_hearing: Optional[datetime]
    outcome: Optional[str] = None
    opposing_party: Optional[str] = None
    opposing_counsel: Optional[str] = None
    client_name: Optional[str] = None
    assigned_to: Optional[str] = None

    model_config = {"from_attributes": True}

    @field_validator("status", "priority", mode="before")
    @classmethod
    def extract_enum(cls, v):
        return v.value if hasattr(v, "value") else v


class CaseCreate(BaseModel):
    client_id: Optional[str] = None
    assigned_user_id: Optional[str] = None
    title: str
    case_no: Optional[str] = None
    type: Optional[str] = None
    description: Optional[str] = None
    court: Optional[str] = None
    status: CaseStatus = CaseStatus.active
    priority: CasePriority = CasePriority.medium
    fee: Money = Decimal("0.00")
    next_hearing: Optional[datetime] = None
    outcome: Optional[str] = None
    opposing_party: Optional[str] = None
    opposing_counsel: Optional[str] = None

    @field_validator("next_hearing", mode="after")
    @classmethod
    def strip_tz(cls, v): return _to_naive_utc(v)

class CaseUpdate(BaseModel):
    title: Optional[str] = None
    case_no: Optional[str] = None
    type: Optional[str] = None
    client_id: Optional[str] = None
    assigned_user_id: Optional[str] = None
    status: Optional[CaseStatus] = None
    priority: Optional[CasePriority] = None
    court: Optional[str] = None
    next_hearing: Optional[datetime] = None
    fee: Optional[Money] = None
    description: Optional[str] = None
    outcome: Optional[str] = None
    opposing_party: Optional[str] = None
    opposing_counsel: Optional[str] = None

    @field_validator("next_hearing", mode="after")
    @classmethod
    def strip_tz(cls, v): return _to_naive_utc(v)


# ─── KYC ──────────────────────────────────────────────────────────────────────

class KYCOut(BaseModel):
    id: str
    client_id: str
    id_type: Optional[str] = None
    id_number: Optional[str] = None
    dob: Optional[datetime] = None
    nationality: Optional[str] = None
    occupation: Optional[str] = None
    pep: bool = False
    source_of_funds: Optional[str] = None
    risk_rating: str = "Low"
    status: str = "Pending"
    verified_by_id: Optional[str] = None
    verified_by_name: Optional[str] = None
    verified_at: Optional[datetime] = None
    expiry_date: Optional[datetime] = None
    notes: Optional[str] = None
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}

    @field_validator("status", mode="before")
    @classmethod
    def extract_enum(cls, v):
        return v.value if hasattr(v, "value") else v


class KYCCreate(BaseModel):
    id_type: Optional[str] = None
    id_number: Optional[str] = None
    dob: Optional[datetime] = None
    nationality: Optional[str] = None
    occupation: Optional[str] = None
    pep: bool = False
    source_of_funds: Optional[str] = None
    risk_rating: str = "Low"
    expiry_date: Optional[datetime] = None
    notes: Optional[str] = None


class ConflictResult(BaseModel):
    has_conflicts: bool
    conflicts: list[dict]


# ─── Invoice ──────────────────────────────────────────────────────────────────

class InvoiceItemOut(BaseModel):
    id: str
    case_id: Optional[str]
    description: Optional[str]
    hours: float            # hours, or quantity for disbursements
    rate: Money
    amount: Money
    model_config = {"from_attributes": True}


PAYMENT_METHODS = ("M-Pesa", "Bank transfer", "Cheque", "Cash", "Card", "Other")
PaymentMethod = Literal["M-Pesa", "Bank transfer", "Cheque", "Cash", "Card", "Other"]


class PaymentOut(BaseModel):
    id: str
    amount: Money
    method: str
    reference: Optional[str]
    paid_on: datetime
    notes: Optional[str]
    recorded_by_id: Optional[str]
    recorded_by: Optional[str] = None
    created_at: datetime
    model_config = {"from_attributes": True}


class InvoiceOut(BaseModel):
    id: str
    tenant_id: str
    client_id: Optional[str]
    number: str
    subtotal: Money
    vat_rate: Money
    vat_amount: Money
    amount: Money
    paid: Money
    status: str
    issued: datetime
    due: Optional[datetime]
    notes: Optional[str]
    voided_at: Optional[datetime] = None
    void_reason: Optional[str] = None
    client_name: Optional[str] = None
    items: List[InvoiceItemOut] = []
    payments: List[PaymentOut] = []

    model_config = {"from_attributes": True}

    @field_validator("status", mode="before")
    @classmethod
    def extract_status(cls, v):
        return v.value if hasattr(v, "value") else v

    @computed_field
    @property
    def balance(self) -> Money:
        return Decimal("0.00") if self.voided_at else self.amount - self.paid

    @property
    def is_void(self) -> bool:
        return self.voided_at is not None


class InvoiceItemCreate(BaseModel):
    case_id: Optional[str] = None
    description: str = Field(min_length=1, max_length=500)
    hours: float = Field(1.0, gt=0, le=10_000)
    rate: Money = Field(ge=0)


class InvoiceCreate(BaseModel):
    client_id: Optional[str] = None
    number: Optional[str] = Field(None, max_length=100)   # generated (FN-2027-0001) when blank
    issued: Optional[datetime] = None
    due: Optional[datetime] = None
    notes: Optional[str] = None
    vat_rate: Money = Field(Decimal("16.00"), ge=0, le=100)
    items: List[InvoiceItemCreate] = Field(min_length=1)

    @field_validator("issued", "due", mode="before")
    @classmethod
    def naive(cls, v):
        return _to_naive_utc(v)


class InvoiceUpdate(BaseModel):
    """Edit a fee note. Line items can only be replaced while nothing has been paid."""
    client_id: Optional[str] = None
    due: Optional[datetime] = None
    notes: Optional[str] = None
    vat_rate: Optional[Money] = Field(None, ge=0, le=100)
    items: Optional[List[InvoiceItemCreate]] = Field(None, min_length=1)

    @field_validator("due", mode="before")
    @classmethod
    def naive(cls, v):
        return _to_naive_utc(v)


class PaymentCreate(BaseModel):
    amount: Money = Field(gt=0)
    method: PaymentMethod
    reference: Optional[str] = Field(None, max_length=120)
    paid_on: Optional[datetime] = None
    notes: Optional[str] = None

    @field_validator("paid_on", mode="before")
    @classmethod
    def naive(cls, v):
        return _to_naive_utc(v)


class VoidRequest(BaseModel):
    reason: str = Field(min_length=3, max_length=500)


# ─── Document ─────────────────────────────────────────────────────────────────

class DocumentOut(BaseModel):
    id: str
    tenant_id: str
    case_id: Optional[str]
    name: str
    type: str
    size: Optional[str]
    tags: Optional[str]
    uploaded_at: datetime
    uploaded_by: Optional[str] = None
    client_name: Optional[str] = None
    case_title: Optional[str] = None

    model_config = {"from_attributes": True}

    @field_validator("type", mode="before")
    @classmethod
    def extract_type(cls, v):
        return v.value if hasattr(v, "value") else v


class DocumentCreate(BaseModel):
    case_id: Optional[str] = None
    name: str
    type: DocumentType = DocumentType.correspondence
    size: Optional[str] = None
    tags: Optional[str] = ""


# ─── Calendar Event ───────────────────────────────────────────────────────────

class EventOut(BaseModel):
    id: str
    tenant_id: str
    case_id: Optional[str]
    lawyer_id: Optional[str]
    title: str
    date: datetime
    time: Optional[str]
    type: str
    court: Optional[str]
    notes: Optional[str]
    priority: str
    lawyer_name: Optional[str] = None
    case_title: Optional[str] = None

    model_config = {"from_attributes": True}

    @field_validator("type", "priority", mode="before")
    @classmethod
    def extract_enum(cls, v):
        return v.value if hasattr(v, "value") else v


class EventCreate(BaseModel):
    case_id: Optional[str] = None
    lawyer_id: Optional[str] = None
    title: str
    date: datetime
    time: Optional[str] = None
    type: EventType = EventType.court_hearing
    court: Optional[str] = None
    notes: Optional[str] = None
    priority: CasePriority = CasePriority.medium

    @field_validator("date", mode="after")
    @classmethod
    def strip_tz(cls, v): return _to_naive_utc(v)

class EventUpdate(BaseModel):
    title: Optional[str] = None
    case_id: Optional[str] = None
    lawyer_id: Optional[str] = None
    date: Optional[datetime] = None
    time: Optional[str] = None
    type: Optional[EventType] = None
    court: Optional[str] = None
    notes: Optional[str] = None
    priority: Optional[CasePriority] = None

    @field_validator("date", mode="after")
    @classmethod
    def strip_tz(cls, v): return _to_naive_utc(v)


# ─── Time Entry ───────────────────────────────────────────────────────────────

class TimeEntryOut(BaseModel):
    id: str
    tenant_id: str
    user_id: Optional[str]
    case_id: Optional[str]
    date: datetime
    description: Optional[str]
    hours: float
    rate: Money
    is_billable: bool
    is_billed: bool
    lawyer_name: Optional[str] = None
    client_name: Optional[str] = None
    amount: Optional[Money] = None

    model_config = {"from_attributes": True}


class TimeEntryCreate(BaseModel):
    case_id: Optional[str] = None
    date: Optional[datetime] = None
    description: Optional[str] = None
    hours: float
    rate: Money
    is_billable: bool = True

class TimeEntryUpdate(BaseModel):
    description: Optional[str] = None
    hours: Optional[float] = None
    is_billable: Optional[bool] = None
    is_billed: Optional[bool] = None


# ─── Dashboard ────────────────────────────────────────────────────────────────

class DashboardStats(BaseModel):
    active_cases: int
    total_clients: int
    total_staff: int
    pending_invoices: int
    overdue_invoices: int
    total_revenue: Money
    total_billed: Money
    unbilled_hours: float
    upcoming_hearings: int
    collection_rate: float


# ─── Onboarding ───────────────────────────────────────────────────────────────

class StorageSetup(BaseModel):
    provider: str = "lexpro_managed"
    bucket_name: Optional[str] = None
    account_id: Optional[str] = None
    access_key_id: Optional[str] = None
    secret_access_key: Optional[str] = None
    region: Optional[str] = None
    endpoint_url: Optional[str] = None


class OnboardingFirm(BaseModel):
    name: str
    specialty: Optional[str] = None
    location: Optional[str] = None
    established: Optional[str] = None
    logo: Optional[str] = None
    color: str = "#D4A843"
    plan: str = "Professional"


class OnboardingAdmin(BaseModel):
    name: str
    email: str
    password: str = Field(min_length=10, max_length=128, description="At least 10 characters")
    phone: Optional[str] = None


class OnboardingRequest(BaseModel):
    firm: OnboardingFirm
    admin: OnboardingAdmin
    storage: StorageSetup


class OnboardingResponse(BaseModel):
    status: str = "ok"
    mfa_setup_required: bool = False
    user: "UserOut"
    tenant: "TenantOut"


# Forward refs
OnboardingResponse.model_rebuild()
