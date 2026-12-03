"""Quantity and time formatting for replies.

Money is formatted by ``thokdesk.pricing.format_inr`` (the single source of truth for ₹ text).
This module formats quantities with Indian digit grouping (``1440`` -> ``"1,440"``) and gives the
checker the exact numbers a rendered validity time can show. Times are in India Standard Time.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal

IST = timezone(timedelta(hours=5, minutes=30), "IST")


def group_indian(whole: int) -> str:
    """Group a non-negative integer the Indian way: ``126500`` -> ``"1,26,500"``."""
    digits = str(whole)
    head, tail = digits[:-3], digits[-3:]
    groups: list[str] = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return ",".join([*groups, tail])


def format_qty(value: Decimal | int) -> str:
    """Format a quantity without trailing zeros: ``Decimal("2.50")`` -> ``"2.5"``, 1440 -> 1,440."""
    number = Decimal(value)
    if number == number.to_integral_value():
        whole = int(number)
        return ("-" if whole < 0 else "") + group_indian(abs(whole))
    return format(number.normalize(), "f")


def to_ist(moment: datetime) -> datetime:
    """Convert an aware datetime to IST. Naive datetimes are taken to be IST already."""
    if moment.tzinfo is None:
        return moment
    return moment.astimezone(IST)


def clock_numbers(moment: datetime) -> frozenset[Decimal]:
    """Every number a rendered ``moment`` can show (day, month, year, 12h/24h hour, minute)."""
    local = to_ist(moment)
    values = {local.day, local.month, local.year, local.hour, hour12(local.hour), local.minute}
    return frozenset(Decimal(v) for v in values)


def hour12(hour: int) -> int:
    """24-hour clock hour to 12-hour clock hour (0 -> 12, 13 -> 1)."""
    return hour % 12 or 12
