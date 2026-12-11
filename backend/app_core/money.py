"""Money maths in integer paise. No floats anywhere (RULES.md #3).

GST on a line is rounded half-up to the nearest paisa. Integer arithmetic is exact,
so no Decimal or float is needed; this is a thin wrapper, not a money library.
"""
from typing import Literal

TaxRate = Literal[5, 18]
TAX_RATES: tuple[int, ...] = (5, 18)


def _check(price_paise: int, qty: int) -> None:
    if type(price_paise) is not int or type(qty) is not int:
        raise TypeError("money values must be int paise / int quantity")
    if price_paise < 0 or qty < 0:
        raise ValueError("money values must be non-negative")


def line_subtotal(price_paise: int, qty: int) -> int:
    _check(price_paise, qty)
    return price_paise * qty


def line_tax(price_paise: int, qty: int, rate: int) -> int:
    """Tax for one line, rounded half-up to the paisa: e.g. 5% of 1010 paise = 50.5 -> 51."""
    if rate not in TAX_RATES:
        raise ValueError(f"tax rate must be one of {TAX_RATES}")
    amount = line_subtotal(price_paise, qty)
    return (amount * rate + 50) // 100


def line_total(price_paise: int, qty: int, rate: int) -> int:
    return line_subtotal(price_paise, qty) + line_tax(price_paise, qty, rate)


def format_inr(paise: int) -> str:
    """'₹1,234.50' without floats (display only). Negative amounts (round-off) get a minus sign."""
    if type(paise) is int and paise < 0:
        return "-" + format_inr(-paise)
    _check(paise, 0)
    rupees, p = divmod(paise, 100)
    return f"₹{rupees:,}.{p:02d}"


def percent_bps(amount: int, bps: int) -> int:
    """amount x bps/10000 (1 bps = 0.01%), rounded half-up to the paisa. Used for the service charge."""
    _check(amount, bps)
    return (amount * bps + 5000) // 10000


def round_to_rupee(paise: int) -> int:
    """Bill total rounded half-up to a whole rupee (50 paise rounds up)."""
    _check(paise, 0)
    return (paise + 50) // 100 * 100


def allocate(amount: int, weights: list[int]) -> list[int]:
    """Split `amount` (may be negative) over weights so the parts add up exactly (largest remainder)."""
    if amount < 0:
        return [-x for x in allocate(-amount, weights)]
    total = sum(weights)
    if not weights:
        return []
    if total == 0:
        return [amount] + [0] * (len(weights) - 1)
    parts = [amount * w // total for w in weights]
    order = sorted(range(len(weights)), key=lambda i: (-(amount * weights[i] % total), i))
    for i in order[: amount - sum(parts)]:
        parts[i] += 1
    return parts
