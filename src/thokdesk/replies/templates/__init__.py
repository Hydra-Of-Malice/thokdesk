"""Reply templates per language, keyed by message kind and reason code.

Three template sets share one key space: ``hi`` (Devanagari), ``hi-Latn`` (Roman Hinglish) and
``en``. Keys look like ``"readback.line"``, ``"clarify.sku"``, ``"nego.counter"`` or
``"notice.<reason_code>"``. Placeholders are ``str.format`` fields filled by ``replies.render``
with already-formatted values; templates never compute anything.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from types import ModuleType

from thokdesk.domain import Language, UnitKind
from thokdesk.replies.formatting import hour12, to_ist
from thokdesk.replies.templates import en, hi, hi_latn

_SETS: dict[Language, ModuleType] = {
    Language.HINDI: hi,
    Language.HINGLISH: hi_latn,
    Language.ENGLISH: en,
}


def phrase(language: Language, key: str, **values: str) -> str:
    """Template ``key`` in ``language`` filled with ``values``; ``KeyError`` if there is none."""
    return _SETS[language].TEMPLATES[key].format(**values)


def has_phrase(language: Language, key: str) -> bool:
    """True if ``language`` has a template for ``key``."""
    return key in _SETS[language].TEMPLATES


def unit_word(language: Language, unit: UnitKind, qty: Decimal | int = 1) -> str:
    """Trade word for ``unit`` ("peti", "पेटी", "case"/"cases"). Only English inflects."""
    if language is Language.ENGLISH and Decimal(qty) != 1:
        return en.PLURALS.get(unit, en.UNITS[unit])
    return _SETS[language].UNITS[unit]


def clock(language: Language, moment: datetime) -> str:
    """A validity time in IST, e.g. ``"4 Dec, shaam 6:00 baje"`` or ``"4 Dec, 6:00 PM"``."""
    local = to_ist(moment)
    templates = _SETS[language]
    return templates.CLOCK.format(
        day=local.day,
        month=templates.MONTHS[local.month - 1],
        period=templates.PERIODS[_period_index(local.hour)],
        hour=hour12(local.hour),
        minute=f"{local.minute:02d}",
    )


def _period_index(hour: int) -> int:
    """Bucket an hour: 0-3 late night, 4-11 morning, 12-15 afternoon, 16-19 evening, 20-23 night."""
    for index, upper in enumerate((4, 12, 16, 20)):
        if hour < upper:
            return index
    return 4


__all__ = ["clock", "en", "has_phrase", "phrase", "unit_word"]
