"""Read matching cues out of a product mention: cleaned name, pack size, price point, word keys.

The same cleaning runs on catalogue names and aliases (in ``index``) and on the buyer's text, so
both sides of every comparison go through identical steps:

1. ``parsing.normalize`` (NFC, lowercase, Devanagari digits, ``₹``), then punctuation becomes
   spaces ("Parle-G" -> "parle g"). Devanagari vowel signs are kept.
2. Pack-size spans ("1kg", "500 ml", "aadha kilo") and price-point spans ("₹5 wala",
   "10 rupay wala") are read into numbers and cut out of the text.
3. Filler and trade-unit words ("wala", "bhejo", "peti", "वो") are dropped. What is left is the
   name.

Words are also reduced to sound keys (``sound_key``) so spelling variants collide in both scripts,
and generic product nouns are mapped to one English noun (``product_noun``) so "namak", "नमक" and
"salt" mean the same thing.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from thokdesk.parsing import devanagari_key, normalize, phonetic_key

# Punctuation to blank out. '.' and '/' survive only between two digits ("1.5kg", "1/2 kg").
_PUNCT_RE = re.compile(r"[-_\\,;:!?'\"()\[\]{}|+&*#@%=<>~^`।॥]|[./](?!\d)|(?<!\d)[./]")
_SPACE_RE = re.compile(r"\s+")
_END = r"(?=[\s.]|$)"  # word end that also works after Devanagari vowel signs

_UNIT_FACTORS: dict[str, float] = {
    **dict.fromkeys(("g", "gm", "gms", "gr", "grm", "gram", "grams", "ग्राम"), 1.0),
    **dict.fromkeys(("kg", "kgs", "kilo", "kilos", "किलो"), 1000.0),
    **dict.fromkeys(("ml", "mls", "मिली", "एमएल"), 1.0),
    **dict.fromkeys(
        ("l", "lt", "ltr", "ltrs", "litre", "litres", "liter", "liters", "लीटर"), 1000.0
    ),
}
_UNIT_ALT = "|".join(sorted(map(re.escape, _UNIT_FACTORS), key=len, reverse=True))
_KILO_ALT = "kg|kilo|किलो|l|ltr|litre|liter|लीटर"
_PACK_RE = re.compile(
    rf"(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>{_UNIT_ALT}){_END}"
    rf"|(?P<frac_n>\d+)\s*/\s*(?P<frac_d>\d+)\s*(?P<frac_unit>{_UNIT_ALT}){_END}"
    rf"|(?P<half>half|aadha|adha|आधा)\s*(?:{_KILO_ALT}){_END}"
    rf"|(?P<quarter>paav|pav|pao|पाव)\s*(?:{_KILO_ALT}){_END}"
)
_WALA = r"(?:wala|wali|wale|vala|vali|vale|वाला|वाली|वाले)"
# ``normalize`` already glues "₹" in front of its number ("10 rupay wala" -> "₹10 wala").
_PRICE_RE = re.compile(rf"₹(?P<rupees>\d+)(?:\s*{_WALA})?{_END}|(?P<bare>\d+)\s*{_WALA}{_END}")

_HINGLISH_FILLERS = (
    "wala wali wale vala vali vale ka ki ke ko do de dena dedo bhejo bhejna bhej bhai bhaiya "
    "bhaiyya chahiye chaiye chahie please plz pls aur and the of wo woh vo voh ye yeh wahi vahi"
)
_UNIT_WORDS = "packet pkt pack pcs pc piece pieces peti dabba dibba box ladi carton ctn case nag"
_DEVANAGARI_FILLERS = (
    "वो वह ये यह वाला वाली वाले का की के को दो दे देना भेजो भेज भाई भैया चाहिए और पेटी डब्बा डिब्बा लड़ी पैकेट"
)
FILLER_WORDS: frozenset[str] = frozenset(
    f"{_HINGLISH_FILLERS} {_UNIT_WORDS} {_DEVANAGARI_FILLERS} ₹".split()  # a lone "₹" too
)
"""Words that never name a product: Hinglish/Hindi fillers and trade-unit words that leak into
product text ("2 *peti* parle g")."""

_COLOURS: dict[str, tuple[str, ...]] = {
    "red": ("lal", "laal", "लाल"),
    "green": ("hara", "hari", "hare", "हरा", "हरी", "हरे"),
    "blue": ("neela", "nila", "neeli", "nili", "नीला", "नीली"),
    "yellow": ("peela", "pila", "peeli", "pili", "पीला", "पीली"),
    "black": ("kala", "kaala", "kali", "काला", "काली"),
    "white": ("safed", "safaid", "सफेद", "सफ़ेद"),
    "orange": ("narangi", "नारंगी"),
    "pink": ("gulabi", "गुलाबी"),
    "brown": ("bhura", "भूरा"),
    "gold": ("sunehra", "sunhera", "सुनहरा"),
}
COLOUR_SYNONYMS: dict[str, str] = {
    word: colour for colour, words in _COLOURS.items() for word in (colour, *words)
}
"""Colour word (Roman or Devanagari) -> English colour, so "lal", "लाल" and "red" agree."""

_PRODUCT_NOUNS: dict[str, tuple[str, ...]] = {
    "salt": ("namak", "nmk", "नमक"),
    "sugar": ("cheeni", "chini", "chinni", "shakkar", "चीनी", "शक्कर"),
    "tea": ("chai", "chay", "chaay", "chaai", "patti", "चाय", "पत्ती"),
    "soap": ("sabun", "saboon", "साबुन"),
    "oil": ("tel", "तेल"),
    "atta": ("aata", "flour", "आटा"),
    "dal": ("daal", "dhal", "दाल"),
    "rice": ("chawal", "chaawal", "चावल"),
    "masala": ("मसाला",),
    "biscuit": ("biscuits", "biskut", "biskit", "biscut", "बिस्कुट", "बिस्किट"),
    "mustard": ("sarson", "sarso", "सरसों", "सरसो"),
}


def clean(text: str) -> str:
    """``parsing.normalize`` plus punctuation removal; keeps digits, ``₹`` and Devanagari."""
    return _SPACE_RE.sub(" ", _PUNCT_RE.sub(" ", normalize(text))).strip()


def _pack_amount(match: re.Match[str]) -> float:
    if match["num"]:
        return float(match["num"]) * _UNIT_FACTORS[match["unit"]]
    if match["frac_n"]:
        denominator = float(match["frac_d"]) or 1.0
        return float(match["frac_n"]) / denominator * _UNIT_FACTORS[match["frac_unit"]]
    return 500.0 if match["half"] else 250.0


def parse_pack_amount(text: str) -> float | None:
    """First pack size in cleaned ``text`` as grams or millilitres ("1kg" -> 1000.0), else None.

    Weight and volume share one scale (1 g ~ 1 ml): shops say "fortune 1 kilo" for a 1 L pouch.
    """
    match = _PACK_RE.search(text)
    return _pack_amount(match) if match else None


def parse_price_point(text: str) -> int | None:
    """Price point in paise from cleaned ``text`` ("₹5 wala", "10 rupay wala" -> 500, 1000)."""
    match = _PRICE_RE.search(text)
    if not match:
        return None
    return int(match["rupees"] or match["bare"]) * 100


def name_text(text: str) -> str:
    """The product-name part of cleaned ``text``: pack/price spans and filler words removed."""
    text = _PRICE_RE.sub(" ", _PACK_RE.sub(" ", text))
    return " ".join(tok for tok in text.split() if tok not in FILLER_WORDS)


def sound_key(word: str) -> str:
    """Sound-alike key of one word, so spelling variants collide.

    Roman words use ``parsing.phonetic_key`` ("kolget" == "colgate"). That key drops Devanagari,
    so other words use its twin ``parsing.devanagari_key``: a consonant skeleton with vowel
    signs, nukta, virama and doubled letters removed and sibilants merged ("बिस्कुट" ==
    "बिसकुट", "जि" == "जी", "शैम्पू" == "सैम्पू").
    """
    if word.isascii():
        return phonetic_key(word) or word
    return devanagari_key(word) or word


PRODUCT_NOUNS: dict[str, str] = {
    clean(word): noun for noun, words in _PRODUCT_NOUNS.items() for word in (noun, *words)
}
"""Generic product noun (English, Hinglish or Devanagari, exact cleaned word) -> English noun, so
"namak", "नमक" and "salt" agree, and so do "sabun" and "soap", "tel" and "oil", "chai patti" and
"tea". Exact words only: the sound keys of "tel", "chai" or "dal" are too short to trust."""


def product_noun(word: str) -> str | None:
    """The English noun a generic product word stands for ("namak" -> "salt"), else None."""
    return PRODUCT_NOUNS.get(word)


def word_key(token: str) -> str:
    """``sound_key`` after mapping colour words and product nouns to English ("lal", "लाल" ->
    "red"; "मसाला" -> "masala"), so a flavour or colour agrees across scripts."""
    token = COLOUR_SYNONYMS.get(token, token)
    return sound_key(PRODUCT_NOUNS.get(token, token))


def word_keys(text: str) -> frozenset[str]:
    """``word_key`` of every non-numeric word in cleaned ``text``."""
    return frozenset(word_key(tok) for tok in text.split() if not tok.isdigit())


@dataclass(frozen=True)
class QueryCues:
    """Everything the matcher reads from one product mention."""

    text: str  # cleaned full text, cues included (for dense retrieval and the reranker)
    name: str  # cleaned name only (for fuzzy, word-coverage and alias matching)
    pack_amount: float | None  # grams / millilitres, if a pack size was written
    price_paise: int | None  # retail price point, if one was written or extracted
    keys: frozenset[str]  # word keys of ``name``, for variant agreement


BARE_PRICE_MAX_PAISE = 5_000
"""Largest bare number read as a price point (₹50). Shops say small packs by price ("parle g
5", "vim bar 10"); larger bare numbers are usually grams ("pepsodent 100", "closeup 150")."""

_BARE_PRICE_RE = re.compile(r"\s(?P<rupees>\d{1,3})$")


def bare_price_point(text: str) -> int | None:
    """A lone number ending cleaned ``text`` ("vim bar 10" -> 1000), else None.

    Shops name packs by price without "wala" ("parle g 5", "vim bar 10"). A trailing word
    ("maggi 12 pack") means no such number.
    """
    match = _BARE_PRICE_RE.search(text)
    return int(match["rupees"]) * 100 if match else None


def read_cues(
    product_text: str,
    price_point_paise: int | None = None,
    *,
    price_points: frozenset[int] = frozenset(),
) -> QueryCues:
    """Build ``QueryCues`` from a product mention. A price point already extracted upstream
    (``OrderLineDraft.price_point_paise``) wins over one read from the text.

    A bare trailing number is read as a price point only if no pack size was written, it is
    the name's only number, it is at most ``BARE_PRICE_MAX_PAISE`` and some catalogue SKU sells
    at that price (``price_points``). It then leaves the name, like "10 wala" does. Otherwise
    it stays a name word: "dettol cool 125" is the 125 g bar, "parle 20-20" a biscuit name.
    """
    text = clean(product_text)
    name = name_text(text)
    pack_amount = parse_pack_amount(text)
    price = price_point_paise or parse_price_point(text)
    if price is None and pack_amount is None:
        bare = bare_price_point(text)
        numbers = sum(tok.isdigit() for tok in name.split())
        if (
            bare is not None
            and numbers == 1
            and bare <= BARE_PRICE_MAX_PAISE
            and bare in price_points
        ):
            price = bare
            name = _BARE_PRICE_RE.sub("", " " + name).strip()
    return QueryCues(
        text=text,
        name=name,
        pack_amount=pack_amount,
        price_paise=price,
        keys=word_keys(name),
    )
