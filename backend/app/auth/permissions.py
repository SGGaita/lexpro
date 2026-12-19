"""Role-based permissions (issue #3).

One table, ``ROLE_PERMISSIONS``, decides what each role may do. Routes declare what they
need with ``Depends(require_permission(Perm.X))``; the frontend receives the same list
from ``/auth/session`` and hides what the user can't do. ``docs/permissions.md`` is
generated from this file (``python -m app.scripts.render_permissions``) and a test keeps
the two in step.
"""
from enum import Enum

from fastapi import Depends, HTTPException, status

from app.auth.deps import get_current_user
from app.models import User, UserRole


class Perm(str, Enum):
    # Clients
    CLIENTS_VIEW = "clients.view"
    CLIENTS_CREATE = "clients.create"
    CLIENTS_EDIT = "clients.edit"
    CLIENTS_DELETE = "clients.delete"
    # Matters / cases
    CASES_VIEW = "cases.view"
    CASES_CREATE = "cases.create"
    CASES_EDIT = "cases.edit"
    CASES_DELETE = "cases.delete"
    CONFLICTS_CHECK = "conflicts.check"
    # Billing
    BILLING_VIEW = "billing.view"
    BILLING_CREATE = "billing.create"
    BILLING_EDIT = "billing.edit"
    # Documents
    DOCUMENTS_VIEW = "documents.view"
    DOCUMENTS_UPLOAD = "documents.upload"
    DOCUMENTS_DELETE = "documents.delete"
    # Calendar
    CALENDAR_VIEW = "calendar.view"
    CALENDAR_EDIT = "calendar.edit"      # create, edit, delete events; sync to Google
    # Time
    TIME_RECORD = "time.record"          # record and change your own time
    TIME_VIEW_ALL = "time.view_all"      # see everyone's time
    TIME_MANAGE = "time.manage"          # change anyone's time
    # KYC / AML
    KYC_VIEW = "kyc.view"
    KYC_EDIT = "kyc.edit"
    KYC_APPROVE = "kyc.approve"
    # Firm administration
    STAFF_VIEW = "staff.view"
    STAFF_MANAGE = "staff.manage"        # add, edit, remove staff; reset two-step verification
    SETTINGS_VIEW = "settings.view"
    SETTINGS_MANAGE = "settings.manage"  # firm profile, storage, integrations
    AUDIT_VIEW = "audit.view"            # read and export the audit log


# Human-readable labels for the docs and the UI.
PERM_LABELS: dict[Perm, str] = {
    Perm.CLIENTS_VIEW: "View clients",
    Perm.CLIENTS_CREATE: "Add clients",
    Perm.CLIENTS_EDIT: "Edit clients",
    Perm.CLIENTS_DELETE: "Delete clients",
    Perm.CASES_VIEW: "View matters",
    Perm.CASES_CREATE: "Open matters",
    Perm.CASES_EDIT: "Edit matters",
    Perm.CASES_DELETE: "Delete matters",
    Perm.CONFLICTS_CHECK: "Run conflict checks",
    Perm.BILLING_VIEW: "View fee notes and invoices",
    Perm.BILLING_CREATE: "Raise fee notes",
    Perm.BILLING_EDIT: "Edit fee notes, record payments",
    Perm.DOCUMENTS_VIEW: "View and download documents",
    Perm.DOCUMENTS_UPLOAD: "Upload documents",
    Perm.DOCUMENTS_DELETE: "Delete documents",
    Perm.CALENDAR_VIEW: "View calendar",
    Perm.CALENDAR_EDIT: "Add, edit and delete events",
    Perm.TIME_RECORD: "Record own time",
    Perm.TIME_VIEW_ALL: "See everyone's time",
    Perm.TIME_MANAGE: "Edit anyone's time",
    Perm.KYC_VIEW: "View KYC",
    Perm.KYC_EDIT: "Collect KYC details",
    Perm.KYC_APPROVE: "Approve or reject KYC",
    Perm.STAFF_VIEW: "View staff list",
    Perm.STAFF_MANAGE: "Manage staff and their access",
    Perm.SETTINGS_VIEW: "View firm settings",
    Perm.SETTINGS_MANAGE: "Change firm settings, storage, integrations",
    Perm.AUDIT_VIEW: "View and export the audit log",
}

P = Perm
_READ_PRACTICE = {P.CLIENTS_VIEW, P.CASES_VIEW, P.DOCUMENTS_VIEW, P.CALENDAR_VIEW, P.STAFF_VIEW, P.KYC_VIEW}
_FEE_EARNER = _READ_PRACTICE | {
    P.CLIENTS_CREATE, P.CLIENTS_EDIT, P.CASES_EDIT, P.CONFLICTS_CHECK,
    P.DOCUMENTS_UPLOAD, P.CALENDAR_EDIT, P.TIME_RECORD, P.KYC_EDIT,
}
_PARTNER = _FEE_EARNER | {
    P.CLIENTS_DELETE, P.CASES_CREATE, P.CASES_DELETE,
    P.BILLING_VIEW, P.BILLING_CREATE, P.BILLING_EDIT,
    P.DOCUMENTS_DELETE, P.TIME_VIEW_ALL, P.TIME_MANAGE, P.KYC_APPROVE, P.SETTINGS_VIEW,
}

ROLE_PERMISSIONS: dict[UserRole, frozenset[Perm]] = {
    UserRole.admin: frozenset(Perm),
    UserRole.senior_partner: frozenset(_PARTNER),
    UserRole.partner: frozenset(_PARTNER),
    UserRole.associate: frozenset(_FEE_EARNER | {P.CASES_CREATE, P.BILLING_VIEW, P.BILLING_CREATE}),
    UserRole.junior_associate: frozenset(_FEE_EARNER),
    UserRole.paralegal: frozenset(_FEE_EARNER - {P.CASES_EDIT}),
    UserRole.accounts: frozenset(_READ_PRACTICE | {
        P.BILLING_VIEW, P.BILLING_CREATE, P.BILLING_EDIT, P.TIME_VIEW_ALL,
    }),
    UserRole.compliance: frozenset(_READ_PRACTICE | {
        P.KYC_EDIT, P.KYC_APPROVE, P.CONFLICTS_CHECK, P.BILLING_VIEW, P.AUDIT_VIEW,
    }),
}


def permissions_for(role: UserRole) -> frozenset[Perm]:
    return ROLE_PERMISSIONS.get(role, frozenset())


def has_permission(user: User, perm: Perm) -> bool:
    return perm in permissions_for(user.role)


def require_permission(perm: Perm):
    """Dependency: the signed-in user, if their role grants ``perm``; otherwise 403."""
    async def checker(user: User = Depends(get_current_user)) -> User:
        if not has_permission(user, perm):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN,
                detail=f"Your role ({user.role.value}) can't do this: {PERM_LABELS[perm].lower()}.",
            )
        return user
    return checker


def render_markdown() -> str:
    roles = list(ROLE_PERMISSIONS)
    lines = [
        "# Permissions",
        "",
        "<!-- Generated from backend/app/auth/permissions.py by "
        "`python -m app.scripts.render_permissions`. Do not edit by hand. -->",
        "",
        "Every write route checks one of these permissions; the app hides actions a role lacks.",
        "Roles marked ✓ have the permission.",
        "",
        "| Permission | Key | " + " | ".join(r.value for r in roles) + " |",
        "|---|---|" + "|".join(":-:" for _ in roles) + "|",
    ]
    for perm in Perm:
        marks = " | ".join("✓" if perm in ROLE_PERMISSIONS[r] else "" for r in roles)
        lines.append(f"| {PERM_LABELS[perm]} | `{perm.value}` | {marks} |")
    lines += [
        "",
        "## Notes",
        "",
        "- **Own time:** anyone with *Record own time* can change or delete only their own entries; "
        "*Edit anyone's time* is needed for other people's.",
        "- **Two-step verification** is required for Admin, Senior Partner and Partner (see `MFA_REQUIRED_ROLES`).",
        "- **Last admin:** a firm can't remove or demote its only Admin.",
        "- Accounts and Compliance are back-office roles: they can read the practice but not change matters.",
        "- **Audit log** is read-only for everyone, including Admin; the database rejects edits and deletes.",
        "",
    ]
    return "\n".join(lines)
