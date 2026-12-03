"""Integer-paise arithmetic and Indian-format rupee rendering.

All money in ThokDesk is integer paise (``₹1 = 100``). Nothing in this module uses floats, so
every result is exact and reproducible.
"""

from __future__ import annotations

PAISE_PER_RUPEE = 100
BASIS_POINTS = 10_000  # 100% in basis points


def ceil_div(numerator: int, denominator: int) -> int:
    """Divide and round up (towards +∞). ``denominator`` must be positive."""
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    return -(-numerator // denominator)


def round_half_up_div(numerator: int, denominator: int) -> int:
    """Divide and round to the nearest integer; exact halves round up (towards +∞)."""
    if denominator <= 0:
        raise ValueError("denominator must be positive")
    return (2 * numerator + denominator) // (2 * denominator)


def round_half_up_to_rupee(paise: int) -> int:
    """Round paise to whole rupees, halves up: 12550 -> 12600, 12549 -> 12500."""
    return round_half_up_div(paise, PAISE_PER_RUPEE) * PAISE_PER_RUPEE


def ceil_to_rupee(paise: int) -> int:
    """Round paise up to whole rupees: 12501 -> 12600, 12500 -> 12500."""
    return ceil_div(paise, PAISE_PER_RUPEE) * PAISE_PER_RUPEE


def format_inr(paise: int) -> str:
    """Render paise as Indian-grouped rupees.

    Paise are shown only when non-zero: ``12650000 -> "₹1,26,500"``, ``12650 -> "₹126.50"``,
    ``-100000 -> "-₹1,000"``.
    """
    sign = "-" if paise < 0 else ""
    rupees, rem = divmod(abs(paise), PAISE_PER_RUPEE)
    digits = str(rupees)
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    groups.append(tail)
    fraction = f".{rem:02d}" if rem else ""
    return f"{sign}₹{','.join(groups)}{fraction}"
