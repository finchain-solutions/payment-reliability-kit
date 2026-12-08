"""Money helpers.

Amounts are stored as integers in minor units (cents, satoshi-like units),
never as floats: 0.1 + 0.2 != 0.3 is not acceptable when money is involved.
"""
from decimal import Decimal, InvalidOperation

CURRENCY_EXPONENTS = {
    "EUR": 2,
    "USD": 2,
    "GBP": 2,
    "UAH": 2,
    "JPY": 0,
    "USDC": 6,
    "USDT": 6,
}


def exponent(currency: str) -> int:
    """Number of decimal places used by a currency."""
    try:
        return CURRENCY_EXPONENTS[currency.upper()]
    except KeyError:
        raise ValueError(f"Unsupported currency: {currency}") from None


def to_minor(amount, currency: str) -> int:
    """Convert a human amount to minor units: ('12.50', 'EUR') -> 1250.

    Floats are rejected, and so is precision the currency cannot hold
    ('12.345' EUR), so rounding never happens silently.
    """
    if isinstance(amount, float):
        raise TypeError("Use str or Decimal for money, never float")
    try:
        value = Decimal(str(amount).strip())
    except InvalidOperation:
        raise ValueError(f"Invalid amount: {amount!r}") from None
    if not value.is_finite():
        raise ValueError(f"Invalid amount: {amount!r}")
    exp = exponent(currency)
    scaled = value.scaleb(exp)
    if scaled != scaled.to_integral_value():
        raise ValueError(f"{amount} has more than {exp} decimals for {currency.upper()}")
    return int(scaled)


def format_minor(minor: int, currency: str) -> str:
    """Format minor units for people: (1250, 'EUR') -> '12.50 EUR'."""
    exp = exponent(currency)
    value = Decimal(minor).scaleb(-exp)
    return f"{value:.{exp}f} {currency.upper()}"
