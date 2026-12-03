"""Read numbers written in digits, Hindi/Hinglish/English words, fractions and compounds.

Grammar (one number)::

    number := head (scale head?)*          "do hazaar paanch sau" = 2500, "ek sau bees" = 120
    head   := prefix? base | fraction      "saade teen" = 3.5, "paune do" = 1.75, "dhai" = 2.5
    base   := digits | cardinal word       "25", "pachees", "पच्चीस"
    scale  := sau | hazaar | lakh

A prefix in front of a scale applies to an implied one: "sawa sau" = 125, "paune sau" = 75.

Two context rules keep ordinary words from becoming quantities:

* "do"/"दो" is the verb "give" after a verb stem ("bhej do", "kar do"), before words such as
  "na"/"bhaiya"/"you", and at the end of a clause that has a recipient ("mujhe maggi do").
  Before a unit or a scale it is always 2 ("toor dal do kilo", "bhej do peti", "do sau").
* Words in ``RISKY_NUMBER_WORDS`` ("saath", "tera", "bara", "pav" ...) count only when a unit word
  follows ("saath packet" = 60 packets), and "saath" never counts after a possessive
  ("iske saath" = "with this").
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal

from thokdesk.parsing.number_words import (
    CARDINALS,
    DO_WORDS,
    FRACTIONS,
    PREFIXES,
    RISKY_NUMBER_WORDS,
    SAATH_POSSESSIVES,
    SCALES,
)
from thokdesk.parsing.text import normalize
from thokdesk.parsing.tokens import Token, tokenize
from thokdesk.parsing.units import unit_for_key
from thokdesk.parsing.vocab import DO_VERB_FOLLOWERS, RANGE_PUNCT, RECIPIENT_PRONOUNS, VERB_STEMS

_SAATH = frozenset({"saath", "sath"})
_CLAUSE_LOOKBACK = 5


@dataclass(frozen=True, slots=True)
class NumberMatch:
    """A number read from ``tokens[start:end]``."""

    value: Decimal
    start: int
    end: int
    spoken: bool  # True if any word (not only digits) was used


def clean_decimal(value: Decimal) -> Decimal:
    """Drop trailing zeros without switching to exponent form (``Decimal("24.00")`` -> ``24``)."""
    if value == value.to_integral_value():
        return Decimal(int(value))
    return value.normalize()


def rupees_to_paise(rupees: Decimal) -> int | None:
    """Rupees as integer paise, or ``None`` if that is not a whole number of paise."""
    paise = rupees * 100
    return int(paise) if paise == paise.to_integral_value() else None


def _digit_value(text: str) -> Decimal:
    if "/" in text:
        numerator, denominator = text.split("/")
        return Decimal(numerator) / Decimal(denominator)
    return Decimal(text.replace(",", ""))


def _token(tokens: list[Token], i: int) -> Token | None:
    return tokens[i] if 0 <= i < len(tokens) else None


def _is_scale(token: Token | None) -> bool:
    return token is not None and token.is_word and token.key in SCALES


def _read_digits(tokens: list[Token], i: int) -> tuple[Decimal, int] | None:
    """Digits, with an optional trailing fraction: "2 1/2", "2½"."""
    token = tokens[i]
    value = _digit_value(token.text)
    nxt = _token(tokens, i + 1)
    if (
        nxt is not None
        and nxt.is_number
        and "/" in nxt.text
        and "/" not in token.text
        and value == value.to_integral_value()
    ):
        return value + _digit_value(nxt.text), i + 2
    return value, i + 1


def _read_head(tokens: list[Token], i: int) -> tuple[Decimal, int, bool] | None:
    """One head (see module grammar): ``(value, next_index, spoken)`` or ``None``."""
    token = _token(tokens, i)
    if token is None:
        return None
    if token.is_number:
        value, end = _read_digits(tokens, i)
        return value, end, False
    if not token.is_word:
        return None
    key = token.key
    if key in PREFIXES:
        offset = PREFIXES[key]
        nxt = _token(tokens, i + 1)
        if nxt is not None and nxt.is_number:
            base, end = _read_digits(tokens, i + 1)
            return base + offset, end, True
        if nxt is not None and nxt.is_word and nxt.key in CARDINALS and not _is_scale(nxt):
            return CARDINALS[nxt.key] + offset, i + 2, True
        if offset == Decimal("0.5"):
            return None  # "saade" alone is not a number
        return Decimal(1) + offset, i + 1, True  # "sawa kilo" = 1.25, "paune" = 0.75
    if key in FRACTIONS:
        return FRACTIONS[key], i + 1, True
    if key in CARDINALS and not _is_scale(token):
        return CARDINALS[key], i + 1, True
    return None


def _read_compound(tokens: list[Token], i: int) -> NumberMatch | None:
    head = _read_head(tokens, i)
    if head is None:
        if not _is_scale(_token(tokens, i)):
            return None
        head = (Decimal(1), i, True)  # bare "sau" / "hazaar"
    value, j, spoken = head
    total = Decimal(0)
    last_scale: Decimal | None = None
    while True:
        scale_token = _token(tokens, j)
        if _is_scale(scale_token) and scale_token is not None:
            scale = SCALES[scale_token.key]
            if last_scale is not None and scale >= last_scale:
                break
            total += value * scale
            last_scale = scale
            spoken = True
            j += 1
            tail = _read_head(tokens, j)
            if tail is None or tail[0] >= scale:
                value = Decimal(0)
                break
            value, j, tail_spoken = tail
            spoken = spoken or tail_spoken
            continue
        break
    total += value
    return NumberMatch(clean_decimal(total), i, j, spoken)


def _do_is_verb(tokens: list[Token], i: int) -> bool:
    """True if the "do"/"दो" at ``tokens[i]`` is the verb "give" rather than the number 2."""
    if _unit_follows(tokens, i + 1) or _is_scale(_token(tokens, i + 1)):
        return False
    prev = _token(tokens, i - 1)
    if prev is not None and prev.is_word and prev.key in VERB_STEMS:
        return True
    nxt = _token(tokens, i + 1)
    if nxt is not None and nxt.is_word:
        return nxt.key in DO_VERB_FOLLOWERS
    if nxt is not None and (nxt.is_number or nxt.text == "(" or nxt.text in RANGE_PUNCT):
        return False
    # End of a clause: "mujhe maggi do" is "give me Maggi"; "lux do" is "Lux 2".
    for back in range(i - 1, max(-1, i - 1 - _CLAUSE_LOOKBACK), -1):
        token = tokens[back]
        if not token.is_word:
            break
        if token.key in RECIPIENT_PRONOUNS:
            return True
    return False


def _unit_follows(tokens: list[Token], j: int) -> bool:
    nxt = _token(tokens, j)
    return nxt is not None and nxt.is_word and unit_for_key(nxt.key) is not None


def read_number(tokens: list[Token], i: int, *, context: bool = True) -> NumberMatch | None:
    """Read one number starting at ``tokens[i]``.

    With ``context=True`` the "do"-as-verb and risky-word rules (module docstring) apply. Use
    ``context=False`` where the position already makes a number certain, e.g. after "₹" or "x".
    """
    token = _token(tokens, i)
    if token is None:
        return None
    if context and token.is_word:
        if token.key in DO_WORDS and _do_is_verb(tokens, i):
            return None
        if token.text in RISKY_NUMBER_WORDS:
            prev = _token(tokens, i - 1)
            if token.text in _SAATH and prev is not None and prev.key in SAATH_POSSESSIVES:
                return None
            match = _read_compound(tokens, i)
            if match is None or not _unit_follows(tokens, match.end):
                return None
            return match
    return _read_compound(tokens, i)


def parse_number_word(token: str) -> Decimal | None:
    """Value of a number written as one word or a short phrase, else ``None``.

    Accepts digits ("25", "1/2"), Roman and Devanagari words ("pachees", "पच्चीस"), fractions
    ("dhai" -> 2.5, "paav" -> 0.25) and phrases ("साढ़े तीन" -> 3.5, "paune do sau" -> 175). The
    whole input must be one number: "do peti" returns ``None`` (use ``parse_quantities``).
    No context rules apply here, so "saath" -> 60.
    """
    tokens = tokenize(normalize(token))
    if not tokens:
        return None
    match = read_number(tokens, 0, context=False)
    if match is None or match.end != len(tokens):
        return None
    return match.value
