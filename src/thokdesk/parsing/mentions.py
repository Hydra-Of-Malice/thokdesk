"""Scan normalized text for every number and say what each one is.

A number in an order message can be a quantity ("2 peti"), a pack size ("1 kg wala"), a price
point ("₹5 wala"), an ambiguous "N wala" ("12 wala box": a box of 12, or the ₹12 pack?), a
multiplier ("x 24"), a range ("do-teen peti"), an asked price ("116 lagao"), a referenced price
("130 bahut zyada hai"), a spend amount ("₹500 ka kaju"), a percentage, a date or a
scheme ("12+2"). ``scan`` labels each one
with a ``MentionKind``; the line builder and ``parse_quantities`` decide what to keep.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Any

from thokdesk.domain.enums import UnitKind
from thokdesk.parsing.codes import code_spans
from thokdesk.parsing.numbers import NumberMatch, read_number, rupees_to_paise
from thokdesk.parsing.text import normalize
from thokdesk.parsing.tokens import Token, tokenize
from thokdesk.parsing.units import MEASURE_UNITS, unit_for_key
from thokdesk.parsing.vocab import (
    ASK_AFTER,
    ASK_POSTPOSITIONS,
    DO_IT_VERBS,
    GIVE_VERBS,
    KA_WORDS,
    MULTIPLIER_PUNCT,
    MULTIPLIER_WORDS,
    PRICE_BEFORE,
    PRICE_COMPLAINT_AFTER,
    RANGE_PUNCT,
    RANGE_WORDS,
    TIME_SURFACE,
    TIME_WORDS,
    WALA_WORDS,
    WANT_VERBS,
)

# Common FMCG retail price points (rupees). A bare "N wala" with one of these is read as a price
# point; any other N ("12 wala", "500 wala") stays ambiguous.
STANDARD_PRICE_POINTS: frozenset[int] = frozenset(
    {1, 2, 3, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 60, 70, 75, 80, 90, 99, 100}
)
# "₹N ka <product>" above this many rupees is a spend amount, not a pack price.
_MAX_PRICE_POINT = 100


class MentionKind(StrEnum):
    """What a number in the text stands for."""

    COUNT = "count"  # "2 peti", "teen", "box 3"
    MEASURE = "measure"  # "5 kg", "saade teen kilo" (pack size or loose quantity)
    PRICE_POINT = "price_point"  # "₹5 wala", "10 rupay wala", bare "5 wala"
    WALA = "wala"  # ambiguous "12 wala box": pack count or price point
    MULTIPLIER = "multiplier"  # "x 24", "qty 24"
    AMBIGUOUS = "ambiguous"  # range "do-teen peti" or conflict "do (3) peti"
    ASK = "ask"  # asked price: "116 lagao", "₹116 karo", "116 me do"
    MONEY = "money"  # other rupee amounts: "₹12,450"
    SPEND = "spend"  # an amount to buy: "₹500 ka kaju" (above any pack price point)
    REFERENCE = "reference"  # referenced price: "130 bahut zyada hai", "rate 130"
    PERCENT = "percent"  # "2% extra"
    TIME = "time"  # "15 tareekh", "2 din"
    SCHEME = "scheme"  # "12+2 free"


QUANTITY_KINDS = frozenset(
    {
        MentionKind.COUNT,
        MentionKind.MEASURE,
        MentionKind.PRICE_POINT,
        MentionKind.WALA,
        MentionKind.MULTIPLIER,
        MentionKind.AMBIGUOUS,
    }
)
PRICE_KINDS = frozenset(
    {MentionKind.ASK, MentionKind.MONEY, MentionKind.REFERENCE, MentionKind.SPEND}
)


@dataclass(frozen=True, slots=True)
class Mention:
    """One labelled number. ``first``/``last`` are token indices (``last`` exclusive)."""

    kind: MentionKind
    value: Decimal
    first: int
    last: int
    start: int
    end: int
    text: str
    unit: UnitKind | None = None
    unit_text: str | None = None
    price_point_paise: int | None = None
    alternatives: tuple[Decimal, ...] = ()
    spoken: bool = False
    descriptor: bool = False  # a pack size such as "1 kg wala": never the ordered quantity

    @property
    def is_bare_count(self) -> bool:
        """A count with no unit ("Dettol saat")."""
        return self.kind is MentionKind.COUNT and self.unit is None


@dataclass(slots=True)
class Scan:
    """Tokens of ``normalize(text)`` plus the mentions found in them."""

    text: str
    tokens: list[Token]
    mentions: list[Mention] = field(default_factory=list)
    skipped: frozenset[int] = frozenset()  # token indices inside item codes

    def mention_at(self, token_index: int) -> Mention | None:
        """The mention covering ``token_index``, if any."""
        for mention in self.mentions:
            if mention.first <= token_index < mention.last:
                return mention
        return None


class _Scanner:
    """Single left-to-right pass over the tokens (see ``scan``)."""

    def __init__(self, text: str, tokens: list[Token], skipped: frozenset[int]) -> None:
        self.text = text
        self.tokens = tokens
        self.skipped = skipped
        self.mentions: list[Mention] = []

    def tok(self, i: int) -> Token | None:
        return self.tokens[i] if 0 <= i < len(self.tokens) and i not in self.skipped else None

    def word_key(self, i: int) -> str | None:
        token = self.tok(i)
        return token.key if token is not None and token.is_word else None

    def unit_at(self, i: int) -> UnitKind | None:
        key = self.word_key(i)
        return unit_for_key(key) if key is not None else None

    def add(self, kind: MentionKind, value: Decimal, first: int, last: int, **extra: Any) -> int:
        start = self.tokens[first].start
        end = self.tokens[last - 1].end
        text = self.text[start:end]
        self.mentions.append(Mention(kind, value, first, last, start, end, text, **extra))
        return last

    def run(self) -> list[Mention]:
        i = 0
        while i < len(self.tokens):
            i = self.step(i)
        return self.mentions

    def step(self, i: int) -> int:
        token = self.tok(i)
        if token is None:
            return i + 1
        if token.kind == "rupee":
            return self.rupee(i)
        if (token.is_word and token.key in MULTIPLIER_WORDS) or token.text in MULTIPLIER_PUNCT:
            end = self.multiplier(i)
            if end is not None:
                return end
        if token.is_word and self.unit_at(i) is not None:
            end = self.unit_first(i)
            if end is not None:
                return end
        number = read_number(self.tokens, i) if i not in self.skipped else None
        if number is None:
            return i + 1
        name_end = self.hyphen_name_end(number)
        if name_end is not None:
            return name_end
        return self.number(number)

    def hyphen_name_end(self, number: NumberMatch) -> int | None:
        """End of a number glued into a name ("2-minute", "20-20", "50-50"), else ``None``.

        Such numbers are part of the product name, never quantities. A range ("2-3") and a
        unit or "wala" after the hyphen ("2-peti", "10-wala") are read normally.
        """
        if number.spoken or number.end != number.start + 1:
            return None
        hyphen, after = self.tok(number.end), self.tok(number.end + 1)
        if hyphen is None or after is None or hyphen.text != "-":
            return None
        if not (self.tokens[number.start].end == hyphen.start and hyphen.end == after.start):
            return None
        if after.is_number:
            return number.end + 2 if after.text == self.tokens[number.start].text else None
        key = after.key if after.is_word else None
        if key is None or self.unit_at(number.end + 1) is not None:
            return None
        return None if key in WALA_WORDS or key in KA_WORDS else number.end

    def rupee(self, i: int) -> int:
        number = read_number(self.tokens, i + 1, context=False)
        if number is None:
            return i + 1
        return self.money(number.value, i, number.end)

    def money(self, value: Decimal, i: int, j: int) -> int:
        """Classify an amount written with ``₹`` (tokens ``i`` to ``j``)."""
        if self.word_key(j) in KA_WORDS and value > _MAX_PRICE_POINT:
            return self.add(MentionKind.SPEND, value, i, j + 1)
        if self.word_key(j) in WALA_WORDS or self.word_key(j) in KA_WORDS:
            return self.add(
                MentionKind.PRICE_POINT, value, i, j + 1, price_point_paise=rupees_to_paise(value)
            )
        if self.names_pack(i, j):
            return self.add(
                MentionKind.PRICE_POINT, value, i, j, price_point_paise=rupees_to_paise(value)
            )
        ask_end = self.ask_end(i, j, priced=True)
        if ask_end is not None:
            return self.add(MentionKind.ASK, value, i, ask_end)
        if self.word_key(j) in PRICE_COMPLAINT_AFTER:
            return self.add(MentionKind.REFERENCE, value, i, j)
        return self.add(MentionKind.MONEY, value, i, j)

    def names_pack(self, i: int, j: int) -> bool:
        """ "parleg ₹5 2 carton": an amount between a product word and a count is the pack."""
        before = self.word_key(i - 1)
        if before is None or before in PRICE_BEFORE:
            return False
        if any(m.first <= i - 1 < m.last for m in self.mentions):
            return False  # "2 peti ₹116 ...": the word before belongs to a count
        count = read_number(self.tokens, j)
        return count is not None and self.unit_at(count.end) is not None

    def multiplier(self, i: int) -> int | None:
        j = i + 1
        nxt = self.tok(j)
        if nxt is not None and nxt.text == ":":
            j += 1
        number = read_number(self.tokens, j, context=False)
        if number is None:
            return None
        unit = self.unit_at(number.end)
        if unit in MEASURE_UNITS:
            return None  # "24 x 1kg": the measure is a pack size, read it normally
        if unit is not None:
            token = self.tokens[number.end]
            return self.add(
                MentionKind.MULTIPLIER,
                number.value,
                i,
                number.end + 1,
                unit=unit,
                unit_text=token.text,
            )
        return self.add(MentionKind.MULTIPLIER, number.value, i, number.end)

    def unit_first(self, i: int) -> int | None:
        """ "box 3", "peti 2": a count unit right before a number that has no unit of its own."""
        unit = self.unit_at(i)
        prev = self.tok(i - 1)
        if unit is None or unit in MEASURE_UNITS or (prev is not None and prev.is_number):
            return None
        number = read_number(self.tokens, i + 1)
        if number is None:
            return None
        after = self.word_key(number.end)
        if self.unit_at(number.end) is not None or after in WALA_WORDS or after in KA_WORDS:
            return None
        return self.add(
            MentionKind.COUNT,
            number.value,
            i,
            number.end,
            unit=unit,
            unit_text=self.tokens[i].text,
            spoken=number.spoken,
        )

    def ask_end(self, first: int, j: int, *, priced: bool = False) -> int | None:
        """End index if the number ending at ``j`` is an asked price, else ``None``."""
        key = self.word_key(j)
        before = self.word_key(first - 1)
        if key in ASK_AFTER:
            return j + 1
        after = self.word_key(j + 1)
        if key in ASK_POSTPOSITIONS and (after in GIVE_VERBS or after in WANT_VERBS):
            return j + 2
        if key in DO_IT_VERBS and (priced or before in PRICE_BEFORE):
            return j + 1
        if before == "final":
            return j
        return None

    def alternatives(self, number: NumberMatch) -> tuple[tuple[Decimal, ...], int]:
        """Echo "do (2)", range "2-3" / "do ya teen" / "do teen": values and end index."""
        j = number.end
        nxt = self.tok(j)
        if nxt is not None and nxt.text == "(":
            echo = read_number(self.tokens, j + 1, context=False)
            close = self.tok(echo.end) if echo is not None else None
            if echo is not None and close is not None and close.text == ")":
                if echo.value == number.value:
                    return (), echo.end + 1
                return (number.value, echo.value), echo.end + 1
        connector = nxt is not None and (
            (nxt.is_word and nxt.key in RANGE_WORDS) or nxt.text in RANGE_PUNCT
        )
        if connector:
            second = read_number(self.tokens, j + 1, context=False)
            if second is not None and second.value > number.value:
                return (number.value, second.value), second.end
        if number.spoken and nxt is not None and nxt.is_word:
            second = read_number(self.tokens, j, context=False)
            if (
                second is not None
                and second.spoken
                and second.end == j + 1
                and number.end == number.start + 1
                and number.value < second.value <= max(number.value * 2, number.value + 2)
                and second.value - number.value <= 10
            ):
                return (number.value, second.value), second.end
        return (), j

    def number(self, number: NumberMatch) -> int:
        first, value = number.start, number.value
        alternatives, j = self.alternatives(number)
        spoken = number.spoken
        nxt = self.tok(j)
        after_rupee = self.tok(j + 1)
        lone_rupee = after_rupee is None or not after_rupee.is_number  # not "2 ₹116"
        if not alternatives and nxt is not None and nxt.kind == "rupee" and lone_rupee:
            return self.money(value, first, j + 1)  # "paanch ₹ wala", "116 ₹ me do"
        if not alternatives and nxt is not None and nxt.text == "+":
            scheme = read_number(self.tokens, j + 1, context=False)
            if scheme is not None:
                return self.add(MentionKind.SCHEME, value, first, scheme.end)
        unit = self.unit_at(j)
        if unit is not None:
            unit_text = self.tokens[j].text
            j += 1
            if alternatives:
                return self.add(
                    MentionKind.AMBIGUOUS,
                    value,
                    first,
                    j,
                    unit=unit,
                    unit_text=unit_text,
                    alternatives=alternatives,
                    spoken=spoken,
                )
            if unit in MEASURE_UNITS:
                key = self.word_key(j)
                descriptor = key in WALA_WORDS or key in KA_WORDS
                return self.add(
                    MentionKind.MEASURE,
                    value,
                    first,
                    j + 1 if descriptor else j,
                    unit=unit,
                    unit_text=unit_text,
                    spoken=spoken,
                    descriptor=descriptor,
                )
            return self.add(
                MentionKind.COUNT, value, first, j, unit=unit, unit_text=unit_text, spoken=spoken
            )
        if alternatives:
            return self.add(
                MentionKind.AMBIGUOUS, value, first, j, alternatives=alternatives, spoken=spoken
            )
        key = self.word_key(j)
        if key in WALA_WORDS or (key in KA_WORDS and self.word_key(j + 1) not in PRICE_BEFORE):
            standard = value == value.to_integral_value() and int(value) in STANDARD_PRICE_POINTS
            if standard and self.unit_at(j + 1) is None:
                return self.add(
                    MentionKind.PRICE_POINT,
                    value,
                    first,
                    j + 1,
                    price_point_paise=rupees_to_paise(value),
                    spoken=spoken,
                )
            return self.add(MentionKind.WALA, value, first, j + 1, spoken=spoken)
        ask_end = self.ask_end(first, j)
        if ask_end is not None:
            return self.add(MentionKind.ASK, value, first, ask_end, spoken=spoken)
        if nxt is not None and nxt.text == "%":
            return self.add(MentionKind.PERCENT, value, first, j + 1)
        if key in TIME_WORDS or (nxt is not None and nxt.text in TIME_SURFACE):
            return self.add(MentionKind.TIME, value, first, j + 1)
        if key in PRICE_COMPLAINT_AFTER or self.word_key(first - 1) in PRICE_BEFORE:
            return self.add(MentionKind.REFERENCE, value, first, j, spoken=spoken)
        return self.add(MentionKind.COUNT, value, first, j, spoken=spoken)


def scan(text: str) -> Scan:
    """Normalize ``text``, tokenize it and label every number (see ``MentionKind``).

    Offsets in the returned mentions index into ``Scan.text`` (= ``normalize(text)``).
    Item codes ("MS-0457") are skipped so their digits never become quantities.
    """
    normalized = normalize(text)
    tokens = tokenize(normalized)
    spans = code_spans(text, normalized)
    skipped = frozenset(
        index
        for index, token in enumerate(tokens)
        if any(start <= token.start and token.end <= end for start, end in spans)
    )
    mentions = _Scanner(normalized, tokens, skipped).run()
    return Scan(normalized, tokens, mentions, skipped)
