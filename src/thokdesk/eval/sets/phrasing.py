"""How shopkeepers write quantities, units and product names, plus split assignment.

All randomness comes from a ``random.Random`` passed in by the caller, so every builder is
deterministic.
"""

from __future__ import annotations

import hashlib
import random
import re
from collections import defaultdict
from collections.abc import Callable, Sequence
from decimal import Decimal

from thokdesk.domain import Language, Sku, UnitKind
from thokdesk.eval.datasets import Split

HI, HL, EN = Language.HINDI, Language.HINGLISH, Language.ENGLISH

ROMAN_NUMBERS = {
    1: "ek",
    2: "do",
    3: "teen",
    4: "char",
    5: "paanch",
    6: "chhe",
    8: "aath",
    10: "das",
    12: "barah",
    20: "bees",
    25: "pachees",
}
HINDI_NUMBERS = {
    1: "एक",
    2: "दो",
    3: "तीन",
    4: "चार",
    5: "पांच",
    6: "छह",
    8: "आठ",
    10: "दस",
    12: "बारह",
    20: "बीस",
    25: "पच्चीस",
}
FRACTIONS = {Decimal("1.5"): {HL: "dedh", HI: "डेढ़"}, Decimal("2.5"): {HL: "dhai", HI: "ढाई"}}
DEVANAGARI_DIGITS = str.maketrans("0123456789", "०१२३४५६७८९")

UNIT_WORDS: dict[Language, dict[UnitKind, tuple[str, ...]]] = {
    HL: {
        UnitKind.CASE: ("peti", "peti", "carton", "ctn"),
        UnitKind.INNER: ("dabba", "box"),
        UnitKind.STRIP: ("ladi",),
        UnitKind.DOZEN: ("darjan", "dozen"),
        UnitKind.PIECE: ("packet", "pcs", "pkt"),
    },
    HI: {
        UnitKind.CASE: ("पेटी", "पेटी", "कार्टन"),
        UnitKind.INNER: ("डिब्बा", "डिब्बे"),
        UnitKind.STRIP: ("लड़ी",),
        UnitKind.DOZEN: ("दर्जन",),
        UnitKind.PIECE: ("पैकेट", "पीस"),
    },
    EN: {
        UnitKind.CASE: ("cases", "cartons", "ctn"),
        UnitKind.INNER: ("boxes", "inners"),
        UnitKind.STRIP: ("strips",),
        UnitKind.DOZEN: ("dozen",),
        UnitKind.PIECE: ("pcs", "pieces", "packets"),
    },
}
_EN_SINGULAR = {
    "cases": "case",
    "cartons": "carton",
    "boxes": "box",
    "inners": "inner",
    "strips": "strip",
    "pieces": "piece",
    "packets": "packet",
}

DEVANAGARI_RE = re.compile("[ऀ-ॿ]")
_PRICE_POINT_RE = re.compile(
    r"(?:₹\s*(\d+))|(?:(\d+)\s*(?:wala|wali|rupay\w*|rs\b|वाला|वाली|रुपये|रुपए))"
)
_VOWELS = "aeiou"


def is_devanagari(text: str) -> bool:
    """True if ``text`` contains any Devanagari letter."""
    return bool(DEVANAGARI_RE.search(text))


def alias_for(sku: Sku, language: Language, rng: random.Random) -> str:
    """A shop-style name for ``sku`` in the script ``language`` uses."""
    devanagari = [a for a in sku.aliases if is_devanagari(a)]
    latin = [a for a in sku.aliases if not is_devanagari(a)]
    if language is HI and devanagari:
        return rng.choice(devanagari)
    if language is EN and rng.random() < 0.5:
        return english_name(sku)
    return rng.choice(latin)


def english_name(sku: Sku) -> str:
    """The invoice name without the price-point suffix, e.g. ``Surf Excel Easy Wash ... 1 kg``."""
    return re.sub(r"\s*\(₹[\d.]+ pack\)$", "", sku.name)


def price_point_in(product_text: str) -> int | None:
    """Price point named in a product phrase ("5 wala", "₹10", "1 rupay"), in paise."""
    match = _PRICE_POINT_RE.search(product_text.lower())
    if not match:
        return None
    return int(match.group(1) or match.group(2)) * 100


def number_text(value: Decimal, language: Language, rng: random.Random) -> str:
    """Write a quantity the way a shopkeeper might: digits, Hindi words or Devanagari digits."""
    if value in FRACTIONS and language is not EN:
        return FRACTIONS[value][language]
    if value != value.to_integral_value():
        return str(value)
    n = int(value)
    roll = rng.random()
    if language is HI:
        if roll < 0.4:
            return str(n).translate(DEVANAGARI_DIGITS)
        if roll < 0.7 and n in HINDI_NUMBERS:
            return HINDI_NUMBERS[n]
        return str(n)
    if language is HL and roll < 0.35 and n in ROMAN_NUMBERS:
        return ROMAN_NUMBERS[n]
    return str(n)


def unit_text(unit: UnitKind, value: Decimal, language: Language, rng: random.Random) -> str:
    """A trade word for ``unit`` in ``language`` (English is singular for one)."""
    word = rng.choice(UNIT_WORDS[language][unit])
    if language is EN and value == 1:
        word = _EN_SINGULAR.get(word, word)
    return word


def quantity_text(
    value: Decimal, unit: UnitKind | None, language: Language, rng: random.Random
) -> str:
    """Number plus unit word, e.g. ``"dedh darjan"``, ``"२ पेटी"`` or ``"3 cases"``."""
    number = number_text(value, language, rng)
    return number if unit is None else f"{number} {unit_text(unit, value, language, rng)}"


def _drop_vowel(word: str) -> str:
    positions = [i for i, c in enumerate(word) if i > 0 and c in _VOWELS]
    return word[: positions[-1]] + word[positions[-1] + 1 :] if positions else word


def _long_vowel(word: str) -> str:
    return word.replace("ee", "i").replace("oo", "u")


def _sound_swap(word: str) -> str:
    return word.replace("w", "v").replace("ph", "f").replace("c", "k", 1)


def _transpose(word: str) -> str:
    return word[:-2] + word[-1] + word[-2]


def _double(word: str) -> str:
    return word[:3] + word[2:]


_TYPOS: tuple[Callable[[str], str], ...] = (
    _drop_vowel,
    _long_vowel,
    _sound_swap,
    _transpose,
    _double,
)


def misspell(text: str, rng: random.Random) -> str:
    """Introduce one realistic typo into a Latin word of five or more letters."""
    tokens = text.split()
    candidates = [i for i, t in enumerate(tokens) if t.isascii() and t.isalpha() and len(t) >= 5]
    if not candidates:
        return text
    i = rng.choice(candidates)
    for typo in rng.sample(_TYPOS, len(_TYPOS)):
        changed = typo(tokens[i])
        if changed != tokens[i]:
            tokens[i] = changed
            break
    return " ".join(tokens)


def stable_hash(text: str) -> str:
    """Hex SHA-256 of ``text`` (stable across runs, unlike ``hash()``)."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def assign_splits[T](
    items: Sequence[T],
    *,
    key: Callable[[T], str],
    stratum: Callable[[T], str],
    test_fraction: float = 0.4,
) -> dict[str, Split]:
    """Stratified, order-independent dev/test split: id -> split.

    Inside each stratum, cases are ordered by the hash of their id and the first
    ``round(n * test_fraction)`` go to test. Adding a case never moves another stratum's cases.
    """
    groups: dict[str, list[T]] = defaultdict(list)
    for item in items:
        groups[stratum(item)].append(item)
    splits: dict[str, Split] = {}
    for members in groups.values():
        ordered = sorted(members, key=lambda m: stable_hash(key(m)))
        n_test = round(len(ordered) * test_fraction)
        for index, member in enumerate(ordered):
            splits[key(member)] = Split.TEST if index < n_test else Split.DEV
    return splits


def format_inr(paise: int) -> str:
    """Indian-style rupees: ``₹1,23,456`` or ``₹126.50`` (paise shown only when non-zero)."""
    rupees, rest = divmod(paise, 100)
    digits = str(rupees)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        digits = ",".join([head, *groups, tail]) if head else ",".join([*groups, tail])
    return f"₹{digits}.{rest:02d}" if rest else f"₹{digits}"
