"""Find every figure in a reply: ₹ amounts, plain numbers, percentages and Hindi number words.

Used by the commitment checker (every figure must be traceable) and by ``polish`` (an LLM
rephrase must keep the same figures). Text is first brought to one canonical form:

* Unicode NFC, Devanagari digits -> ASCII, Latin lowercased (``thokdesk.parsing.normalize``);
* ``Rs``, ``Rs.``, ``INR``, ``rupaye``, ``रुपये``, ``रु.`` -> ``₹``;
* line breaks are kept, so a promise pattern cannot run from one line into the next.

Digit groups are read the Indian way (``1,26,500``) and the Western way (``126,500``).
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from decimal import Decimal

from thokdesk.domain import QuantityMention
from thokdesk.parsing import normalize

_QuantityParser = Callable[[str], list[QuantityMention]]
_parse_quantities: _QuantityParser | None
try:  # Built in parallel by the parsing module; until it lands, only digits are read.
    from thokdesk.parsing import parse_quantities as _parse_quantities
except ImportError:  # pragma: no cover - depends on the parsing module's progress
    _parse_quantities = None

_DEVANAGARI_RUPEE = re.compile(r"(?:रुपये|रुपए|रुपया|रुपयों|रु\.?(?=\s*\d))\s*")
_NUMBER = r"\d{1,3}(?:,\d{2})+,\d{3}|\d{1,3}(?:,\d{3})+|\d+"
_FIGURE_RE = re.compile(
    rf"(?P<pre>₹\s*)?(?P<num>(?:{_NUMBER})(?:\.\d+)?)(?P<post>\s*(?:₹(?!\s*\d)|/-|%))?"
)

AMOUNT = "amount"
NUMBER = "number"
PERCENT = "percent"
WORD = "word"  # a number written in words next to a unit ("do peti")


@dataclass(frozen=True, slots=True)
class Figure:
    """One figure found in text. ``value`` is in rupees for amounts, plain otherwise."""

    kind: str  # AMOUNT | NUMBER | PERCENT | WORD
    value: Decimal
    text: str

    @property
    def paise(self) -> int | None:
        """The amount in integer paise, or ``None`` if it is not a whole number of paise."""
        paise = self.value * 100
        return int(paise) if paise == paise.to_integral_value() else None


def canonical(text: str) -> str:
    """Normalise ``text`` line by line for figure and phrase matching (see module docstring)."""
    lines = (normalize(_DEVANAGARI_RUPEE.sub("₹", line)) for line in text.splitlines())
    return "\n".join(lines)


def extract_figures(canonical_text: str) -> list[Figure]:
    """Every digit figure in already-canonical text, in order of appearance."""
    figures = []
    for match in _FIGURE_RE.finditer(canonical_text):
        value = Decimal(match["num"].replace(",", ""))
        post = (match["post"] or "").strip()
        if post == "%":
            kind = PERCENT
        elif match["pre"] or post:
            kind = AMOUNT
        else:
            kind = NUMBER
        figures.append(Figure(kind, value, match.group(0).strip()))
    return figures


def word_figures(canonical_text: str) -> list[Figure]:
    """Quantities written in words next to a unit ("do peti", "ढाई दर्जन").

    Uses ``thokdesk.parsing.parse_quantities`` when it is available; returns nothing otherwise.
    Bare number words without a unit are skipped, because Hinglish uses "do" and "ek" in
    ordinary phrases ("bata do", "ek baar").
    """
    if _parse_quantities is None:
        return []
    return [
        Figure(WORD, mention.value, mention.text)
        for mention in _parse_quantities(canonical_text)
        if mention.unit is not None and not any(ch.isdigit() for ch in mention.text)
    ]


def figure_signature(text: str) -> list[tuple[str, Decimal]]:
    """Sorted (kind, value) pairs of every figure in raw ``text``, for before/after comparison."""
    canonical_text = canonical(text)
    figures = extract_figures(canonical_text) + word_figures(canonical_text)
    return sorted((figure.kind, figure.value) for figure in figures)


def words_available() -> bool:
    """True if Hindi number words are being read (the parsing module provides them)."""
    return _parse_quantities is not None
