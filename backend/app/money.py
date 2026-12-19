"""Money helpers: amounts are Decimal, rounded half-up to the cent."""
from decimal import ROUND_HALF_UP, Decimal

CENT = Decimal("0.01")


def to_money(value) -> Decimal:
    return Decimal(str(value if value is not None else 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def line_amount(hours, rate) -> Decimal:
    """hours (float) × rate (Decimal) → Decimal to the cent."""
    return to_money(Decimal(str(hours or 0)) * to_money(rate))
