"""Compare two readings of the same voice note (primary STT vs cross-check STT).

Only numbers are compared, because product spellings differ harmlessly between recognisers
("parle ji" vs "parle g") while a misheard "do" vs "das" changes the order.
"""

from __future__ import annotations

from decimal import Decimal

from thokdesk.domain.enums import ReasonCode
from thokdesk.domain.orders import ExtractionResult, OrderLineDraft

_Signature = tuple[str, str, str, str]


def _canonical(value: Decimal | int | None) -> str:
    if value is None:
        return "-"
    return format(Decimal(value).normalize(), "f")


def _signature(line: OrderLineDraft) -> _Signature:
    return (
        _canonical(line.quantity),
        line.unit.value if line.unit is not None else "-",
        _canonical(line.price_point_paise),
        _canonical(line.asked_unit_price_paise),
    )


def compare_readings(a: ExtractionResult, b: ExtractionResult) -> list[ReasonCode]:
    """``[ASR_DISAGREEMENT]`` if the readings differ in line count, quantities or units.

    Price points and asked prices are compared too, since they are numbers heard in the same
    audio. Line order is ignored. Returns ``[]`` when the readings agree.
    """
    if len(a.lines) != len(b.lines):
        return [ReasonCode.ASR_DISAGREEMENT]
    if sorted(map(_signature, a.lines)) != sorted(map(_signature, b.lines)):
        return [ReasonCode.ASR_DISAGREEMENT]
    return []
