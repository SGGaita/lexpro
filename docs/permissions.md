# Permissions

<!-- Generated from backend/app/auth/permissions.py by `python -m app.scripts.render_permissions`. Do not edit by hand. -->

Every write route checks one of these permissions; the app hides actions a role lacks.
Roles marked ✓ have the permission.

| Permission | Key | Admin | Senior Partner | Partner | Associate | Junior Associate | Paralegal | Accounts | Compliance |
|---|---|:-:|:-:|:-:|:-:|:-:|:-:|:-:|:-:|
| View clients | `clients.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Add clients | `clients.create` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| Edit clients | `clients.edit` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| Delete clients | `clients.delete` | ✓ | ✓ | ✓ |  |  |  |  |  |
| View matters | `cases.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Open matters | `cases.create` | ✓ | ✓ | ✓ | ✓ |  |  |  |  |
| Edit matters | `cases.edit` | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |  |
| Delete matters | `cases.delete` | ✓ | ✓ | ✓ |  |  |  |  |  |
| Run conflict checks | `conflicts.check` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| View fee notes and invoices | `billing.view` | ✓ | ✓ | ✓ | ✓ |  |  | ✓ | ✓ |
| Raise fee notes | `billing.create` | ✓ | ✓ | ✓ | ✓ |  |  | ✓ |  |
| Edit fee notes, record payments | `billing.edit` | ✓ | ✓ | ✓ |  |  |  | ✓ |  |
| View and download documents | `documents.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Upload documents | `documents.upload` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| Delete documents | `documents.delete` | ✓ | ✓ | ✓ |  |  |  |  |  |
| View calendar | `calendar.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Add, edit and delete events | `calendar.edit` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| Record own time | `time.record` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  |  |
| See everyone's time | `time.view_all` | ✓ | ✓ | ✓ |  |  |  | ✓ |  |
| Edit anyone's time | `time.manage` | ✓ | ✓ | ✓ |  |  |  |  |  |
| View KYC | `kyc.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Collect KYC details | `kyc.edit` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |  | ✓ |
| Approve or reject KYC | `kyc.approve` | ✓ | ✓ | ✓ |  |  |  |  | ✓ |
| View staff list | `staff.view` | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ | ✓ |
| Manage staff and their access | `staff.manage` | ✓ |  |  |  |  |  |  |  |
| View firm settings | `settings.view` | ✓ | ✓ | ✓ |  |  |  |  |  |
| Change firm settings, storage, integrations | `settings.manage` | ✓ |  |  |  |  |  |  |  |
| View and export the audit log | `audit.view` | ✓ |  |  |  |  |  |  | ✓ |

## Notes

- **Own time:** anyone with *Record own time* can change or delete only their own entries; *Edit anyone's time* is needed for other people's.
- **Two-step verification** is required for Admin, Senior Partner and Partner (see `MFA_REQUIRED_ROLES`).
- **Last admin:** a firm can't remove or demote its only Admin.
- Accounts and Compliance are back-office roles: they can read the practice but not change matters.
- **Audit log** is read-only for everyone, including Admin; the database rejects edits and deletes.
