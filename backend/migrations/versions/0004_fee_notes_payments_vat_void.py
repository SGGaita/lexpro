"""Fee notes: payments table, VAT fields, voiding (issue #7).

Existing fee notes keep their totals: subtotal = amount, no VAT, and any amount
already marked paid becomes one "opening balance" payment so paid = sum(payments).

fee notes: payments, VAT, void

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-20 14:39:59.374571

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0004'
down_revision: Union[str, None] = '0003'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('payments',
    sa.Column('id', sa.UUID(as_uuid=False), nullable=False),
    sa.Column('tenant_id', sa.UUID(as_uuid=False), nullable=False),
    sa.Column('invoice_id', sa.UUID(as_uuid=False), nullable=False),
    sa.Column('amount', sa.Numeric(precision=14, scale=2), nullable=False),
    sa.Column('method', sa.String(length=30), nullable=False),
    sa.Column('reference', sa.String(length=120), nullable=True),
    sa.Column('paid_on', sa.DateTime(), nullable=False),
    sa.Column('notes', sa.Text(), nullable=True),
    sa.Column('recorded_by_id', sa.UUID(as_uuid=False), nullable=True),
    sa.Column('created_at', sa.DateTime(), nullable=False),
    sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['recorded_by_id'], ['users.id'], ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['tenant_id'], ['tenants.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    op.add_column('invoices', sa.Column('subtotal', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False))
    op.add_column('invoices', sa.Column('vat_rate', sa.Numeric(precision=5, scale=2), server_default='0', nullable=False))
    op.add_column('invoices', sa.Column('vat_amount', sa.Numeric(precision=14, scale=2), server_default='0', nullable=False))
    op.add_column('invoices', sa.Column('voided_at', sa.DateTime(), nullable=True))
    op.add_column('invoices', sa.Column('void_reason', sa.Text(), nullable=True))
    op.add_column('invoices', sa.Column('voided_by_id', sa.UUID(as_uuid=False), nullable=True))
    op.create_foreign_key('fk_invoices_voided_by', 'invoices', 'users', ['voided_by_id'], ['id'], ondelete='SET NULL')
    op.create_index('ix_payments_invoice', 'payments', ['invoice_id'])
    op.execute("UPDATE invoices SET subtotal = amount")
    op.execute("""
        INSERT INTO payments (id, tenant_id, invoice_id, amount, method, reference, paid_on, notes, created_at)
        SELECT gen_random_uuid(), tenant_id, id, paid, 'Other', NULL, COALESCE(issued, now()),
               'Opening balance: paid before payments were tracked', now()
        FROM invoices WHERE paid > 0
    """)


def downgrade() -> None:
    op.drop_constraint('fk_invoices_voided_by', 'invoices', type_='foreignkey')
    op.drop_column('invoices', 'voided_by_id')
    op.drop_column('invoices', 'void_reason')
    op.drop_column('invoices', 'voided_at')
    op.drop_column('invoices', 'vat_amount')
    op.drop_column('invoices', 'vat_rate')
    op.drop_column('invoices', 'subtotal')
    op.drop_index('ix_payments_invoice', table_name='payments')
    op.drop_table('payments')
