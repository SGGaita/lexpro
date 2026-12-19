"""Money columns from double precision to NUMERIC(14,2).

Floats can't hold shillings and cents exactly (0.1 + 0.2 != 0.3), which breaks
totals, VAT and reconciliation. Existing values are rounded to the cent.

money columns to numeric

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-20 00:02:25.683298

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0002'
down_revision: Union[str, None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


MONEY_COLUMNS = [
    ("cases", "fee"),
    ("invoice_items", "rate"),
    ("invoice_items", "amount"),
    ("invoices", "amount"),
    ("invoices", "paid"),
    ("time_entries", "rate"),
    ("users", "billable_rate"),
]


def upgrade() -> None:
    for table, column in MONEY_COLUMNS:
        op.alter_column(
            table, column,
            existing_type=sa.DOUBLE_PRECISION(precision=53),
            type_=sa.Numeric(precision=14, scale=2),
            postgresql_using=f"round({column}::numeric, 2)",
        )


def downgrade() -> None:
    for table, column in MONEY_COLUMNS:
        op.alter_column(
            table, column,
            existing_type=sa.Numeric(precision=14, scale=2),
            type_=sa.DOUBLE_PRECISION(precision=53),
            postgresql_using=f"{column}::double precision",
        )
